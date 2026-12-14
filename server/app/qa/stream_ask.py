from typing import Optional, List
import time

from app.retrieval.retrieve import retrieve_per_file_async

from app.memory.memory import (
    add_message_async
)

from app.qa.query_rewriter import (
    rewrite_query_async
)

from app.llm.gemini import (
    GeminiSafetyBlocked,
    stream_answer_async
)
from app.qa.claim_verification import verify_claim_stream

from app.qa.ask import build_context

from app.agent.router import classify_query
from app.agent.agentic_qa import retrieve_agent_evidence
from app.agent.handlers import (
    handle_document_summary,
    handle_aggregation,
    handle_comparison,
)
from app.logging_utils import get_logger, log_event, log_exception
from app.tracing import mark_trace_error, trace_stage
from app.vectorstore.supabase_client import (
    CHAT_STORAGE_UNAVAILABLE,
    ChatStorageUnavailable,
    insert_chat_turn,
    requires_durable_chat,
)

logger = get_logger("docify.chat")


async def stream_question(
    question: str,
    user_id: str = "default_tenant",
    session_id: Optional[str] = None,
    selected_files: Optional[List[str]] = None
):
    final_answer = ""
    t0 = time.perf_counter()
    log_event(logger, "chat.started", has_session=session_id is not None, selected_file_count=len(selected_files or []), question_chars=len(question or ""))

    try:
        t = time.perf_counter()
        with trace_stage("chat.rewrite"):
            rewritten_question = await rewrite_query_async(
                question,
                user_id=user_id,
                session_id=session_id
            )
        log_event(logger, "chat.rewrite", duration_ms=round((time.perf_counter() - t) * 1000, 2), changed=rewritten_question != question)

        t = time.perf_counter()
        with trace_stage("chat.classify"):
            intent = await classify_query(rewritten_question, selected_files or [])
        log_event(logger, "chat.classify", intent=intent, duration_ms=round((time.perf_counter() - t) * 1000, 2))

        if intent == "document_summary":
            async for token in handle_document_summary(
                rewritten_question, selected_files or [], user_id
            ):
                final_answer += token
                yield token

        elif intent == "aggregation":
            async for token in handle_aggregation(
                rewritten_question, selected_files or [], user_id
            ):
                final_answer += token
                yield token

        elif intent == "comparison":
            async for token in handle_comparison(
                rewritten_question, selected_files or [], user_id,
                selected_files or []
            ):
                final_answer += token
                yield token

        else:
            t = time.perf_counter()
            with trace_stage("chat.retrieve"):
                if intent == "agent_retrieval":
                    chunks = await retrieve_agent_evidence(
                        rewritten_question, user_id=user_id, selected_files=selected_files,
                        search=retrieve_per_file_async,
                    )
                else:
                    chunks = await retrieve_per_file_async(
                        rewritten_question, user_id=user_id, selected_files=selected_files,
                    )
            log_event(logger, "chat.retrieve", chunk_count=len(chunks), duration_ms=round((time.perf_counter() - t) * 1000, 2))

            if not chunks:
                final_answer = "I couldn't find evidence in the available documents to answer this question."
                yield final_answer

            else:
                async for token in _stream_rag_answer(question, rewritten_question, chunks):
                    final_answer += token
                    yield token

        log_event(logger, "chat.answer_ready", duration_ms=round((time.perf_counter() - t0) * 1000, 2), answer_chars=len(final_answer))

    except ChatStorageUnavailable:
        if requires_durable_chat():
            raise
        yield CHAT_STORAGE_UNAVAILABLE
        return
    except GeminiSafetyBlocked:
        log_event(logger, "chat.safety_blocked")
        notice = "This request or response was stopped by the content safety filter."
        if final_answer:
            notice = f"\n\n{notice}"
        final_answer += notice
        yield notice
    except Exception as e:
        mark_trace_error()
        log_exception(logger, "chat.pipeline", e)
        error_msg = (
            "Sorry — I hit an error while retrieving or generating an answer. "
            "Please try again in a moment."
        )
        final_answer = error_msg
        yield error_msg

    if requires_durable_chat():
        if session_id:
            with trace_stage("chat.persist"):
                await insert_chat_turn(session_id, user_id, question, final_answer)
        return

    try:
        with trace_stage("chat.persist"):
            await add_message_async(
                "user",
                question,
                user_id=user_id,
                session_id=session_id
            )
            await add_message_async(
                "assistant",
                final_answer,
                user_id=user_id,
                session_id=session_id
            )
    except ChatStorageUnavailable:
        yield "\n\nChat history could not be saved. Please try again."


async def _stream_rag_answer(question, rewritten_question, chunks):
    context = build_context(chunks)

    image_paths = []
    page_renders = []

    for chunk in chunks:
        images = chunk.get("images", [])
        image_paths.extend(images)
        page_render = chunk.get("page_render")
        if page_render:
            page_renders.append(page_render)

    image_paths = list(set(image_paths))
    page_renders = list(set(page_renders))

    prompt = f"""
You are a helpful AI assistant answering questions from documents.

Answer in clean markdown format. Use:
- **bold** for key terms
- bullet points for lists
- code blocks for any code/technical content

Only answer from the provided context. If uncertain, say so.
Keep each factual statement together with any qualifications it needs.

QUESTION:
{question}

REWRITTEN QUESTION:
{rewritten_question}

CONTEXT:
{context}

Provide a well-formatted answer in markdown. List sources at the end as:
**Sources:** [file.pdf, page X], [file2.pdf, page Y]

If you quote or reference a YouTube video, include the exact timestamp in the format [MM:SS] as a citation, like:
**Sources:** [YouTube - Title (ID).txt, 12:34]
"""

    t = time.perf_counter()
    token_count = 0
    tokens = stream_answer_async(
        prompt,
        image_paths=image_paths + page_renders
    )
    async for token in verify_claim_stream(tokens, question, chunks):
        token_count += 1
        yield token
    log_event(logger, "chat.verified_stream", fragment_count=token_count, duration_ms=round((time.perf_counter() - t) * 1000, 2))
