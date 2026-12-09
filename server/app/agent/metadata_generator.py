"""
Document Metadata Generator — Phase A of Multi-Tier RAG.

Generates structured metadata (summary, tables, key entities) for each
uploaded PDF using gemini-3.5-flash (large context window, free tier).

Metadata is stored on disk at:
    data/metadata/{user_id}/.by-filename/{filename}.json

This module is called asynchronously in a background thread after
chunk indexing completes, so it never blocks upload job completion.
"""

import os
import json
import asyncio
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, TypeAdapter

from app.llm.gemini import generate_answer_async
from app.ingestion.artifacts import ARTIFACT_NAMESPACE, document_lock, parsed_artifact


BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
METADATA_DIR = os.path.join(BASE_DIR, "data", "metadata")

# Use the large-context model for metadata extraction
METADATA_MODEL = "gemini-3.5-flash"
# Cap input to ~300K chars (~75K tokens) — well within 1M token limit
MAX_TEXT_CHARS = 300_000


METADATA_POLICY_VERSION = 1


class DocumentTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: str | int
    title: str
    headers: list[str]
    rows: list[list[str]]


_TABLES = TypeAdapter(list[DocumentTable])
_ENTITIES = TypeAdapter(list[str])


async def _generate_summary(text: str, filename: str) -> str:
    try:
        response = await generate_answer_async(
            json.dumps({"filename": filename, "document_text": text}, ensure_ascii=False),
            model=METADATA_MODEL,
            temperature=0.3,
            max_output_tokens=4096,
            task_instruction=(
                "Summarize the document's topic, findings, and conclusions in three paragraphs. "
                "Use the JSON document_text as evidence."
            ),
        )
        return response or ""
    except Exception as error:
        print(f"[metadata] Summary generation failed for {filename}: {error}")
        return ""


async def _extract_tables(text: str) -> list:
    try:
        response = await generate_answer_async(
            json.dumps({"document_text": text}, ensure_ascii=False),
            model=METADATA_MODEL,
            temperature=0.1,
            task_instruction=(
                "Extract only tables present in document_text. Return a JSON array of objects with "
                "page (number or 'unknown'), title, headers (strings), and rows (arrays of strings). "
                "Return [] when the document has no tables."
            ),
            response_mime_type="application/json",
        )
        tables = _TABLES.validate_json(response or "[]", strict=True)
        return [table.model_dump() for table in tables]
    except Exception as error:
        print(f"[metadata] Table extraction failed: {error}")
        return []


async def _extract_entities(text: str) -> list:
    try:
        response = await generate_answer_async(
            json.dumps({"document_text": text}, ensure_ascii=False),
            model=METADATA_MODEL,
            temperature=0.1,
            max_output_tokens=2048,
            task_instruction=(
                "Extract up to 15 named entities, metrics, and key topics present in document_text. "
                "Return a JSON array of strings."
            ),
            response_mime_type="application/json",
        )
        return _ENTITIES.validate_json(response or "[]", strict=True)[:15]
    except Exception as error:
        print(f"[metadata] Entity extraction failed: {error}")
        return []


async def generate_document_metadata(
    chunks: list,
    filename: str,
    user_id: str,
) -> dict:
    """
    Generate all metadata artifacts for a document concurrently.

    Args:
        chunks: List of parsed chunk dicts (from the parsed JSON file).
        filename: Original PDF filename (e.g. "report.pdf").
        user_id: Clerk tenant ID.

    Returns:
        The metadata dict that was saved to disk.
    """
    # Build the full document text with page markers
    full_text = "\n\n".join(
        f"[Page {c.get('page', '?')}]\n{c['text']}" for c in chunks
    )
    truncated_text = full_text[:MAX_TEXT_CHARS]

    # Run all three extractions concurrently — if one fails, others still proceed
    summary, tables, entities = await asyncio.gather(
        _generate_summary(truncated_text, filename),
        _extract_tables(truncated_text),
        _extract_entities(truncated_text),
        return_exceptions=False,
    )

    # Handle gather exceptions gracefully
    if isinstance(summary, BaseException):
        print(f"[metadata] Summary task exception: {summary}")
        summary = ""
    if isinstance(tables, BaseException):
        print(f"[metadata] Tables task exception: {tables}")
        tables = []
    if isinstance(entities, BaseException):
        print(f"[metadata] Entities task exception: {entities}")
        entities = []

    metadata = {
        "filename": filename,
        "user_id": user_id,
        "page_count": len(set(str(c.get("page", "")) for c in chunks)),
        "chunk_count": len(chunks),
        "summary": summary,
        "tables": tables,
        "has_structured_data": isinstance(tables, list) and len(tables) > 0,
        "key_entities": entities,
        "generated_at": datetime.utcnow().isoformat(),
    }

    return metadata


async def generate_and_save_metadata(
    chunks: list,
    filename: str,
    user_id: str,
) -> None:
    """
    Generate metadata and persist to disk.
    Called from a background thread in upload.py.
    """
    if not chunks:
        return
    try:
        metadata = await generate_document_metadata(chunks, filename, user_id)
        await asyncio.to_thread(_publish_metadata, filename, user_id, chunks[0]["id"], metadata)
    except Exception as e:
        print(f"[metadata] Failed to generate/save metadata for '{filename}': {e}")


def _publish_metadata(filename: str, user_id: str, first_chunk_id: str, metadata: dict) -> None:
    with document_lock(user_id, filename):
        source = Path(BASE_DIR, "data", "cleaned_pdfs", user_id, filename)
        parsed = parsed_artifact(Path(BASE_DIR, "data", "parsed", user_id), filename)
        if not source.is_file() or parsed is None or not parsed.is_file():
            return
        with parsed.open(encoding="utf-8") as file:
            current_chunks = json.load(file)
        if not current_chunks or current_chunks[0].get("id") != first_chunk_id:
            return

        output = Path(METADATA_DIR, user_id, ARTIFACT_NAMESPACE, f"{filename}.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix(".tmp")
        try:
            metadata["first_chunk_id"] = first_chunk_id
            metadata["policy_version"] = METADATA_POLICY_VERSION
            temporary.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
