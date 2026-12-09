import os
import json
import math
from pathlib import Path
from app.ingestion.artifacts import parsed_artifact


BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PARSED_DIR = os.path.join(BASE_DIR, "data", "parsed")

os.makedirs(PARSED_DIR, exist_ok=True)

_SCORE_FIELDS = ("vector_score", "bm25_score", "rerank_score")


def _candidate_scores(hit):
    return {
        field: value
        for field in _SCORE_FIELDS
        if isinstance(value := hit.get(field), (int, float)) and math.isfinite(value)
    }


def load_document(
    source_file,
    user_id: str = "default_tenant"
):
    if not isinstance(source_file, str) or not source_file or source_file in {".", ".."} or any(
        char in source_file for char in "/\\:\x00"
    ):
        return []
    if not (Path(PARSED_DIR).parent / "cleaned_pdfs" / user_id / source_file).is_file():
        return []
    path = parsed_artifact(os.path.join(PARSED_DIR, user_id), source_file)

    if path is None or not path.is_file():
        print(f"Warning: Parsed file {path} not found on disk. Returning empty chunk list.")
        return []

    try:
        with open(path, "r", encoding="utf-8") as f:
            chunks = json.load(f)
        return [chunk for chunk in chunks if chunk.get("source_file") == source_file]
    except Exception as e:
        print(f"Error loading parsed document {path}: {e}")
        return []


def _current_document(filename, user_id, documents):
    if filename not in documents:
        chunks = load_document(filename, user_id)
        positions = {chunk["id"]: position for position, chunk in enumerate(chunks)}
        documents[filename] = chunks, positions
    return documents[filename]


def resolve_retrieval_hits(hits, user_id, selected_files=None, documents=None):
    """Treat index hits as references. Read evidence from current tenant artifacts."""
    sources = set(selected_files or [])
    if documents is None:
        documents = {}
    resolved = []
    for hit in hits:
        filename, chunk_id = hit.get("source_file"), hit.get("id")
        if not isinstance(filename, str) or not isinstance(chunk_id, str):
            continue
        if (sources and filename not in sources) or hit.get("user_id", user_id) != user_id:
            continue
        chunks, positions = _current_document(filename, user_id, documents)
        position = positions.get(chunk_id)
        if position is not None:
            resolved.append({**chunks[position], **_candidate_scores(hit), "parent_chunk_index": position})
    return resolved


def expand_parent_context(
    retrieved_chunks,
    window_size: int = 1,
    user_id: str = "default_tenant"
):

    expanded_chunks = []

    seen = set()
    documents = {}

    for chunk in resolve_retrieval_hits(retrieved_chunks, user_id, documents=documents):
        all_chunks, _ = documents[chunk["source_file"]]
        parent_index = chunk["parent_chunk_index"]

        start = max(
            0,
            parent_index - window_size
        )

        end = min(
            len(all_chunks),
            parent_index + window_size + 1
        )

        for i in range(start, end):

            candidate = all_chunks[i]

            if candidate["id"] in seen:
                continue

            seen.add(candidate["id"])

            # Copy candidate and preserve scores if IDs match
            expanded_chunk = candidate.copy()

            # Match by ID and copy scores
            if candidate["id"] == chunk["id"]:
                expanded_chunk.update(_candidate_scores(chunk))

            expanded_chunks.append(expanded_chunk)

    return expanded_chunks
