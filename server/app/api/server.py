import os
import json
import asyncio
import re
import time
from collections import Counter
from typing import Annotated, Optional, List
from pathlib import Path
from uuid import UUID

# Load server/.env before any app modules that construct Gemini clients.
from app.config_env import load_app_env

load_app_env()

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx
from fastapi import FastAPI, UploadFile, BackgroundTasks, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse, PlainTextResponse

from pydantic import BaseModel, Field, StringConstraints

from app.qa.stream_ask import stream_question
from app.agent.handlers import load_all_parsed_chunks, load_metadata
from app.api.auth import get_current_user
from app.api.cors import configure_cors
from app.api.request_logging import HEADER, RequestLoggingMiddleware
from app.logging_utils import get_logger, log_event, log_exception
from app.tracing import mark_trace_error, record_chat_prompt
from app.vectorstore.supabase_client import (
    CHAT_STORAGE_UNAVAILABLE,
    ChatStorageUnavailable,
    chat_session_belongs_to,
    create_chat_session,
    list_chat_sessions,
    list_chat_messages,
    rename_chat_session,
    requires_durable_chat,
)

from app.api.upload import (
    upload_pdf,
    get_job_status,
    get_all_jobs,
    list_uploaded_files,
    delete_uploaded_file,
    upload_youtube_url
)
from app.api.paths import sanitize_filename, resolve_under_user_dir
from app.ingestion.artifacts import ARTIFACT_NAMESPACE, parsed_artifact, pending_artifact
from app.ingestion import private_storage


class YouTubeRequest(BaseModel):
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
    transcript: Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150000)]] = None


# Record start time to report uptime on the health endpoint
START_TIME = time.time()

app = FastAPI(title="Docify API", version="1.0.0")
logger = get_logger("docify.api")

async def restore_documents(user_id: str):
    if private_storage.enabled():
        await asyncio.to_thread(private_storage.hydrate, Path(BASE_DIR, "data"), user_id)


@app.exception_handler(private_storage.DocumentStorageUnavailable)
async def document_storage_unavailable(_request, _error):
    return JSONResponse(status_code=503, content={"detail": "Document storage is temporarily unavailable. Please try again."})


@app.exception_handler(ChatStorageUnavailable)
async def chat_storage_unavailable(_request, _error):
    return JSONResponse(status_code=503, content={"detail": CHAT_STORAGE_UNAVAILABLE})


configure_cors(app, os.environ)
app.add_middleware(RequestLoggingMiddleware)


@app.exception_handler(Exception)
async def internal_server_error(request, _error):
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error."},
        headers={HEADER: request.state.request_id},
    )


class ChatRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
    session_id: Optional[UUID] = None
    selected_files: Optional[List[str]] = Field(default=None, max_length=50)


@app.post("/chat")
async def chat(
    request: ChatRequest,
    user_id: str = Depends(get_current_user),
    accept: Annotated[str, Header()] = "",
):
    session_id = str(request.session_id) if request.session_id is not None else None
    durable = requires_durable_chat()
    if durable and session_id is None:
        raise HTTPException(status_code=422, detail="A chat session is required to save this conversation.")
    if session_id is not None:
        await require_owned_session(session_id, user_id)

    await restore_documents(user_id)
    selected_files = list(dict.fromkeys(request.selected_files or []))
    sources_dir = Path(BASE_DIR, "data", "cleaned_pdfs").resolve()
    root = (sources_dir / user_id).resolve()
    for filename in selected_files:
        if not filename or len(filename) > 255 or any(char in filename for char in "/\\:\x00"):
            raise HTTPException(status_code=422, detail="Invalid selected document name.")
        # Check the tenant's source directory before any Gemini calls or retrieval.
        source = (root / filename).resolve()
        if root.parent != sources_dir or source.parent != root or not source.is_file():
            raise HTTPException(status_code=404, detail="A selected document is unavailable.")
        if pending_artifact(Path(BASE_DIR, "data", "parsed", user_id), filename).is_file():
            raise HTTPException(status_code=409, detail="A selected document is not indexed yet. Check its upload status and try again.")

    record_chat_prompt(request.question)
    log_event(
        logger, "chat.accepted", has_session=session_id is not None,
        selected_file_count=len(selected_files), question_chars=len(request.question),
    )

    async def event_generator():
        async for token in stream_question(
            request.question,
            user_id=user_id,
            session_id=session_id,
            selected_files=selected_files or None
        ):
            yield token

    if "application/x-ndjson" in accept:
        async def chat_events():
            try:
                async for token in event_generator():
                    yield json.dumps({"type": "delta", "text": token}) + "\n"
            except ChatStorageUnavailable as error:
                mark_trace_error()
                log_exception(logger, "chat.stream_storage", error)
                yield json.dumps({"type": "error", "text": CHAT_STORAGE_UNAVAILABLE}) + "\n"
                return
            yield '{"type":"done"}\n'

        return StreamingResponse(
            chat_events(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    if durable:
        # A response becomes successful only after the whole turn is committed.
        return PlainTextResponse("".join([token async for token in event_generator()]))

    return StreamingResponse(
        event_generator(),
        media_type="text/plain"
    )


@app.get("/chat/sessions")
async def get_sessions(user_id: str = Depends(get_current_user)):
    """List all chat sessions for the authenticated user."""
    return await list_chat_sessions(user_id)


class CreateSessionRequest(BaseModel):
    title: str
    filename: Optional[str] = None


@app.post("/chat/sessions")
async def create_session(request: CreateSessionRequest, user_id: str = Depends(get_current_user)):
    """Create a new chat session for the authenticated user."""
    return await create_chat_session(user_id, request.title, request.filename)


class RenameSessionRequest(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


@app.patch("/chat/sessions/{session_id}")
async def rename_session(
    session_id: UUID, request: RenameSessionRequest, user_id: str = Depends(get_current_user),
):
    session = await rename_chat_session(str(session_id), user_id, request.title)
    if session is None:
        raise HTTPException(status_code=404, detail="Chat session not found.")
    return session


@app.delete("/upload/files/{filename}")
async def delete_file(filename: str, user_id: str = Depends(get_current_user)):
    """Delete an uploaded PDF file and all its dependencies from the workspace."""
    await restore_documents(user_id)
    return await delete_uploaded_file(filename, user_id)


async def require_owned_session(session_id: str, user_id: str) -> None:
    try:
        owned = await chat_session_belongs_to(session_id, user_id)
    except httpx.HTTPError as error:
        raise HTTPException(status_code=503, detail="Could not verify chat session. Please retry.") from error
    if not owned:
        raise HTTPException(status_code=404, detail="Chat session not found.")


@app.get("/chat/sessions/{session_id}/messages")
async def get_session_messages(session_id: UUID, user_id: str = Depends(get_current_user)):
    """List all chat messages for a specific session."""
    await require_owned_session(str(session_id), user_id)
    return await list_chat_messages(str(session_id), user_id)


@app.post("/upload")
async def upload(
    file: UploadFile,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user)
):
    """
    Upload a PDF file (max 50MB).

    The file will be saved to data/cleaned_pdfs/{user_id}/ and processed
    through the complete pipeline (parse → chunk → index).
    """
    await restore_documents(user_id)
    return await upload_pdf(file, background_tasks, user_id=user_id)


@app.post("/upload/youtube")
async def upload_youtube(
    request: YouTubeRequest,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user)
):
    """
    Ingest a YouTube video transcript.
    """
    await restore_documents(user_id)
    if request.transcript is None:
        return await upload_youtube_url(request.url, background_tasks, user_id=user_id)
    return await upload_youtube_url(
        request.url, background_tasks, user_id=user_id, transcript=request.transcript,
    )


@app.get("/upload/files")
async def list_files(user_id: str = Depends(get_current_user)):
    """List all indexed PDF files for the authenticated user."""
    await restore_documents(user_id)
    return await list_uploaded_files(user_id=user_id)


@app.get("/health")
def health():
    """Lightweight health check used by load balancers and deployment platforms."""
    return {
        "status": "ok",
        "uptime_seconds": int(time.time() - START_TIME),
    }


@app.head("/health")
def health_head():
    """Allow HEAD probes to pass without returning a body."""
    return {}


@app.get("/upload/status/{job_id}")
async def job_status(job_id: str, user_id: str = Depends(get_current_user)):
    """Get the status of a processing job."""
    return get_job_status(job_id, user_id=user_id)


@app.get("/upload/jobs")
async def all_jobs(user_id: str = Depends(get_current_user)):
    """Get all processing jobs."""
    return get_all_jobs(user_id=user_id)


def _page_render_dir(filename: str, user_id: str):
    source = resolve_under_user_dir(os.path.join(BASE_DIR, "data", "cleaned_pdfs"), user_id, filename=filename)
    if not os.path.isfile(source):
        return None
    parsed_dir = resolve_under_user_dir(os.path.join(BASE_DIR, "data", "parsed"), user_id)
    parsed = parsed_artifact(parsed_dir, filename)
    if parsed is None or not parsed.is_file():
        return None
    base = os.path.join(BASE_DIR, "data", "page_renders")
    if parsed.parent.name == ARTIFACT_NAMESPACE:
        return resolve_under_user_dir(base, user_id, ARTIFACT_NAMESPACE, filename)
    return resolve_under_user_dir(base, user_id, parsed.stem)


@app.get("/files/preview")
async def get_page_preview(filename: str, page: int, user_id: str = Depends(get_current_user)):
    """Serve a pre-rendered PNG thumbnail for a specific page of an uploaded PDF."""
    safe_filename = sanitize_filename(filename)
    await restore_documents(user_id)
    page_render_dir = _page_render_dir(safe_filename, user_id)
    if page_render_dir:
        image_path = resolve_under_user_dir(page_render_dir, filename=f"page_{page}.png")
        if os.path.exists(image_path):
            return FileResponse(image_path, media_type="image/png")

    return JSONResponse(status_code=404, content={"message": "Preview not found"})


@app.get("/files/pdf")
async def get_pdf_file(filename: str, user_id: str = Depends(get_current_user)):
    """Serve the raw file bytes for in-browser rendering (e.g. PDF.js or text files)."""
    safe_filename = sanitize_filename(filename)
    await restore_documents(user_id)
    pdf_path = resolve_under_user_dir(
        os.path.join(BASE_DIR, "data", "cleaned_pdfs"),
        user_id,
        filename=safe_filename,
    )
    if os.path.exists(pdf_path) and (
        not private_storage.enabled()
        or not pending_artifact(Path(BASE_DIR, "data", "parsed", user_id), safe_filename).is_file()
    ):
        ext = os.path.splitext(safe_filename)[1].lower()
        media_type = "text/plain" if ext == ".txt" else "application/pdf"
        return FileResponse(
            pdf_path,
            media_type=media_type,
            headers={"Content-Disposition": f'inline; filename="{safe_filename}"'},
        )
    return JSONResponse(status_code=404, content={"message": "File not found"})


@app.get("/files/info")
async def get_file_info(filename: str, user_id: str = Depends(get_current_user)):
    """Get metadata about an uploaded PDF, including total page count from pre-renders."""
    safe_filename = sanitize_filename(filename)
    await restore_documents(user_id)
    page_render_dir = _page_render_dir(safe_filename, user_id)

    total_pages = 0
    if page_render_dir and os.path.isdir(page_render_dir):
        png_files = [f for f in os.listdir(page_render_dir) if f.startswith("page_") and f.endswith(".png")]
        total_pages = len(png_files)

    return {"filename": safe_filename, "total_pages": total_pages}


@app.get("/files/questions")
async def get_file_questions(filename: str, user_id: str = Depends(get_current_user)):
    safe_filename = sanitize_filename(filename)
    await restore_documents(user_id)
    root = Path(BASE_DIR, "data", "cleaned_pdfs").resolve()
    tenant = Path(resolve_under_user_dir(str(root), user_id)).resolve()
    source = (tenant / safe_filename).resolve()
    parsed_root = Path(BASE_DIR, "data", "parsed").resolve()
    directory = Path(resolve_under_user_dir(str(parsed_root), user_id)).resolve()
    if (
        tenant.parent != root or source.parent != tenant or not source.is_file()
        or directory.parent != parsed_root
    ):
        raise HTTPException(status_code=404, detail="Indexed source not found")
    parsed = await asyncio.to_thread(parsed_artifact, directory, safe_filename)
    if parsed is None or not parsed.is_file() or not parsed.resolve().is_relative_to(directory):
        raise HTTPException(status_code=404, detail="Indexed source not found")

    metadata = await asyncio.to_thread(load_metadata, safe_filename, user_id) or {}
    topics = metadata.get("key_entities")
    topics = topics if isinstance(topics, list) else []
    if not topics:
        chunks = await asyncio.to_thread(load_all_parsed_chunks, safe_filename, user_id)
        sample = " ".join(str(chunk.get("text", ""))[:1200] for chunk in chunks[:5])
        stop_words = {"about", "after", "before", "could", "document", "every", "first", "other", "should",
                      "their", "there", "these", "those", "through", "under", "using", "which", "while", "would"}
        words = re.findall(r"[^\W\d_]{5,30}", sample.casefold())
        topics = [word for word, _ in Counter(word for word in words if word not in stop_words).most_common(6)]
    title = safe_filename[:160]
    labels = {}
    for topic in topics[:12]:
        if not isinstance(topic, str):
            continue
        label = " ".join(topic.split())
        if 1 <= len(label) <= 80 and any(char.isalnum() for char in label) and all(char not in label for char in "?<>"):
            labels.setdefault(label.casefold(), label)
        if len(labels) == 6:
            break
    labels = list(labels.values())
    questions = [f"What does {title} say about {label}?" for label in labels[:2]]
    questions.append(f"Summarize the key points in {title}.")
    if len(questions) < 3:
        questions.append(f"What are the main conclusions in {title}?")
    return {"questions": questions, "topics": labels}

