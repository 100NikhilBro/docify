from typing import Optional, List
import os
import json
import re
import threading
from pathlib import Path

from rank_bm25 import BM25Okapi
from app.ingestion.artifacts import parsed_artifact
from app.logging_utils import get_logger, log_event, log_exception

logger = get_logger("docify.bm25")


BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PARSED_DIR = os.path.join(BASE_DIR, "data", "parsed")

os.makedirs(PARSED_DIR, exist_ok=True)

# Lock to synchronize swaps and captures of user indexes
_lock = threading.Lock()

# Dictionary to hold user-specific indexes: {user_id: (BM25Okapi, all_chunks)}
_user_indexes = {}


def _terms(text: str):
    return re.findall(r"\w+", text.casefold())


def _load_chunks_internal_user(user_id: str):
    """Internal helper to load user-specific chunks from disk."""
    user_parsed_dir = os.path.join(BASE_DIR, "data", "parsed", user_id)
    if not os.path.isdir(user_parsed_dir):
        return [], []

    new_chunks = []
    source_dir = Path(BASE_DIR, "data", "cleaned_pdfs", user_id)
    if not source_dir.is_dir():
        return [], []

    for source in sorted(source_dir.iterdir()):
        path = parsed_artifact(user_parsed_dir, source.name)
        if not source.is_file() or path is None or not path.is_file():
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                chunks = json.load(f)
                new_chunks.extend(chunk for chunk in chunks if chunk.get("source_file") == source.name)
        except Exception as e:
            log_exception(logger, "bm25.load_source", e)

    new_tokenized_chunks = [
        _terms(chunk["text"])
        for chunk in new_chunks
    ]
    return new_chunks, new_tokenized_chunks


def reload_index(user_id: str = "default_tenant"):
    """Reload all chunks from parsed JSON files and rebuild BM25 index for user thread-safely."""
    new_chunks, new_tokenized_chunks = _load_chunks_internal_user(user_id)
    new_bm25 = BM25Okapi(new_tokenized_chunks) if new_tokenized_chunks else None

    # Swap references atomically under lock
    with _lock:
        _user_indexes[user_id] = (new_bm25, new_chunks)

    log_event(logger, "bm25.reloaded", chunk_count=len(new_chunks))


def bm25_search(
    query: str,
    user_id: str = "default_tenant",
    top_k: int = 5,
    selected_files: Optional[List[str]] = None
):
    # Check if index needs to be lazy-loaded
    needs_reload = False
    with _lock:
        if user_id not in _user_indexes:
            needs_reload = True

    if needs_reload:
        reload_index(user_id)

    # Retrieve current user references atomically under lock
    with _lock:
        current_bm25, current_chunks = _user_indexes.get(user_id, (None, []))

    if not current_bm25:
        return []

    tokenized_query = _terms(query)
    query_terms = set(tokenized_query)

    # Perform scores calculation lock-free on captured references
    scores = current_bm25.get_scores(
        tokenized_query
    )

    scored_results = [
        (chunk, score)
        for chunk, score, frequencies in zip(current_chunks, scores, current_bm25.doc_freqs)
        if not query_terms.isdisjoint(frequencies)
    ]

    if selected_files:
        selected_files_set = set(selected_files)
        scored_results = [
            (chunk, score) for chunk, score in scored_results
            if chunk.get("source_file") in selected_files_set
        ]

    scored_results.sort(
        key=lambda x: x[1],
        reverse=True
    )

    results = []

    for chunk, score in scored_results[:top_k]:
        # Copy the chunk dictionary to prevent cross-request mutation of global chunks
        chunk_copy = chunk.copy()
        chunk_copy["bm25_score"] = float(score)
        results.append(chunk_copy)

    return results
