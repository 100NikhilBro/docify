from typing import Optional, List
from functools import partial
import anyio
import time
from app.embeddings.embedder import get_embedding, get_embedding_async

from app.vectorstore.qdrant_client import COLLECTION_NAME, client

from app.retrieval.reranker import rerank_chunks, rerank_chunks_async
from app.retrieval.bm25_index import bm25_search
from app.retrieval.parent_retrieval import expand_parent_context, resolve_retrieval_hits
from app.logging_utils import get_logger, log_event, log_exception

logger = get_logger("docify.retrieve")

def _merge_available_results(vector_results, keyword_results, user_id, selected_files):
    """Use surviving evidence and preserve outages when neither branch has hits."""
    candidates = []
    errors = []
    documents = {}
    for result in (vector_results, keyword_results):
        if isinstance(result, Exception):
            errors.append(result)
            log_exception(logger, "retrieve.branch", result)
            candidates.append([])
        else:
            candidates.append(resolve_retrieval_hits(result, user_id, selected_files, documents))
    if errors and not any(candidates):
        raise errors[0]
    return merge_results(*candidates)


def _ensure_collection_exists() -> None:
    """Fail fast with a clear error if pdf_rag is missing (do not touch other collections)."""
    try:
        names = {c.name for c in client.get_collections().collections}
    except Exception as e:
        raise RuntimeError(f"Qdrant unreachable while listing collections: {e}") from e
    if COLLECTION_NAME not in names:
        raise RuntimeError(
            f"Qdrant collection '{COLLECTION_NAME}' does not exist. "
            "Re-run document indexing so vectors are upserted into pdf_rag. "
            "Other collections on this cluster are left untouched."
        )


def vector_search(
    query: str,
    limit: int = 10,
    user_id: str = "default_tenant",
    selected_files: Optional[List[str]] = None
):
    _ensure_collection_exists()
    t = time.perf_counter()
    query_embedding = get_embedding(query, task_type="RETRIEVAL_QUERY")
    logger.info("retrieve.embed dims=%s in %.2fs", len(query_embedding), time.perf_counter() - t)

    from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny
    must_conditions = [
        FieldCondition(key="user_id", match=MatchValue(value=user_id))
    ]
    if selected_files:
        must_conditions.append(
            FieldCondition(key="source_file", match=MatchAny(any=selected_files))
        )
    query_filter = Filter(must=must_conditions)

    t = time.perf_counter()
    try:
        results = client.query_points(
            collection_name=COLLECTION_NAME,
            query=query_embedding,
            query_filter=query_filter,
            limit=limit,
        )
    except Exception as e:
        log_exception(logger, "retrieve.qdrant", e)
        raise

    chunks = []

    for result in results.points:

        payload = dict(result.payload or {})

        payload["vector_score"] = result.score
        payload["id"] = str(result.id)

        chunks.append(payload)

    log_event(logger, "retrieve.qdrant", hit_count=len(chunks), selected_file_count=len(selected_files or []),
              duration_ms=round((time.perf_counter() - t) * 1000, 2))
    return chunks


def merge_results(
    vector_chunks,
    bm25_chunks
):

    merged = {}

    # Add vector chunks first
    for chunk in vector_chunks:
        merged[chunk["id"]] = chunk

    # Merge BM25 scores into existing chunks (don't overwrite)
    for chunk in bm25_chunks:

        chunk_id = chunk["id"]

        if chunk_id in merged:
            # Preserve vector scores, add BM25 score
            existing = merged[chunk_id]
            if "bm25_score" in chunk:
                existing["bm25_score"] = chunk["bm25_score"]
        else:
            # New chunk from BM25
            merged[chunk_id] = chunk

    return list(merged.values())


def retrieve_chunks(
    query: str,
    vector_limit: int = 10,
    bm25_limit: int = 10,
    rerank_top_k: int = 5,
    user_id: str = "default_tenant",
    selected_files: Optional[List[str]] = None
):

    vector_chunks = vector_search(
        query,
        limit=vector_limit,
        user_id=user_id,
        selected_files=selected_files
    )

    bm25_chunks = bm25_search(
        query,
        user_id=user_id,
        top_k=bm25_limit,
        selected_files=selected_files
    )

    merged_chunks = _merge_available_results(vector_chunks, bm25_chunks, user_id, selected_files)
    if not merged_chunks:
        return []

    reranked_chunks = rerank_chunks(
        query,
        merged_chunks,
        top_k=rerank_top_k
    )

    expanded_chunks = expand_parent_context(
        reranked_chunks,
        window_size=1,
        user_id=user_id
    )
    
    return expanded_chunks


async def vector_search_async(
    query: str,
    limit: int = 10,
    user_id: str = "default_tenant",
    selected_files: Optional[List[str]] = None
):
    _ensure_collection_exists()
    t = time.perf_counter()
    query_embedding = await get_embedding_async(query, task_type="RETRIEVAL_QUERY")
    logger.info("retrieve.embed_async dims=%s in %.2fs", len(query_embedding), time.perf_counter() - t)

    from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny
    must_conditions = [
        FieldCondition(key="user_id", match=MatchValue(value=user_id))
    ]
    if selected_files:
        must_conditions.append(
            FieldCondition(key="source_file", match=MatchAny(any=selected_files))
        )
    query_filter = Filter(must=must_conditions)

    t = time.perf_counter()
    try:
        results = await anyio.to_thread.run_sync(
            partial(
                client.query_points,
                collection_name=COLLECTION_NAME,
                query=query_embedding,
                query_filter=query_filter,
                limit=limit
            )
        )
    except Exception as e:
        log_exception(logger, "retrieve.qdrant_async", e)
        raise

    chunks = []
    for result in results.points:
        payload = dict(result.payload or {})
        payload["vector_score"] = result.score
        payload["id"] = str(result.id)
        chunks.append(payload)

    log_event(logger, "retrieve.qdrant_async", hit_count=len(chunks), selected_file_count=len(selected_files or []),
              duration_ms=round((time.perf_counter() - t) * 1000, 2))
    return chunks


async def retrieve_chunks_async(
    query: str,
    vector_limit: int = 10,
    bm25_limit: int = 10,
    rerank_top_k: int = 5,
    user_id: str = "default_tenant",
    selected_files: Optional[List[str]] = None
):
    import asyncio
    t0 = time.perf_counter()
    vector_task = vector_search_async(query, limit=vector_limit, user_id=user_id, selected_files=selected_files)
    bm25_task = anyio.to_thread.run_sync(
        partial(bm25_search, query, user_id=user_id, top_k=bm25_limit, selected_files=selected_files)
    )

    results = await asyncio.gather(vector_task, bm25_task, return_exceptions=True)
    merged_chunks = await anyio.to_thread.run_sync(_merge_available_results, *results, user_id, selected_files)
    if not merged_chunks:
        return []

    t = time.perf_counter()
    reranked_chunks = await rerank_chunks_async(
        query,
        merged_chunks,
        top_k=rerank_top_k
    )
    logger.info(
        "retrieve.rerank in=%s out=%s in %.2fs",
        len(merged_chunks),
        len(reranked_chunks),
        time.perf_counter() - t,
    )

    expanded_chunks = await anyio.to_thread.run_sync(
        partial(expand_parent_context, reranked_chunks, window_size=1, user_id=user_id)
    )
    logger.info(
        "retrieve.done expanded=%s total=%.2fs",
        len(expanded_chunks),
        time.perf_counter() - t0,
    )

    return expanded_chunks


async def retrieve_per_file_async(
    query: str,
    quota_per_file: int = 5,
    rerank_top_k: int = 7,
    user_id: str = "default_tenant",
    selected_files: Optional[List[str]] = None,
    min_per_file: int = 1,
):
    """
    Retrieve with per-file quotas, then enforce minimum coverage per file in
    the final set so one document cannot monopolize all rerank slots.

    For single-file or no-selection cases, delegates to retrieve_chunks_async.
    """
    import asyncio
    from collections import defaultdict
    from qdrant_client.models import Filter, FieldCondition, MatchValue

    if not selected_files or len(selected_files) <= 1:
        return await retrieve_chunks_async(
            query,
            user_id=user_id,
            selected_files=selected_files,
            rerank_top_k=rerank_top_k,
        )

    # Issue one vector search per active file concurrently
    async def _search_one_file(filename: str, query_embedding):
        results = await anyio.to_thread.run_sync(
            partial(
                client.query_points,
                collection_name=COLLECTION_NAME,
                query=query_embedding,
                query_filter=Filter(must=[
                    FieldCondition(key="user_id", match=MatchValue(value=user_id)),
                    FieldCondition(key="source_file", match=MatchValue(value=filename)),
                ]),
                limit=quota_per_file,
            )
        )
        chunks = []
        for r in results.points:
            p = dict(r.payload or {})
            p["vector_score"] = r.score
            p["id"] = str(r.id)
            chunks.append(p)
        return chunks

    async def _search_selected_files():
        await anyio.to_thread.run_sync(_ensure_collection_exists)
        query_embedding = await get_embedding_async(query, task_type="RETRIEVAL_QUERY")
        results = await asyncio.gather(
            *[_search_one_file(filename, query_embedding) for filename in selected_files],
            return_exceptions=True,
        )
        chunks = []
        errors = []
        for result in results:
            if isinstance(result, Exception):
                log_exception(logger, "retrieve.per_file_qdrant", result)
                errors.append(result)
            else:
                chunks.extend(result)
        if errors and not chunks:
            raise errors[0]
        return chunks

    # BM25 across all active files (already supports selected_files filtering)
    keyword_task = anyio.to_thread.run_sync(
        partial(
            bm25_search,
            query,
            user_id=user_id,
            top_k=quota_per_file * len(selected_files),
            selected_files=selected_files,
        )
    )

    results = await asyncio.gather(_search_selected_files(), keyword_task, return_exceptions=True)
    merged_chunks = await anyio.to_thread.run_sync(_merge_available_results, *results, user_id, selected_files)
    if not merged_chunks:
        return []

    # Score all merged candidates, then apply fair selection
    scored_chunks = await rerank_chunks_async(
        query,
        merged_chunks,
        top_k=max(len(merged_chunks), 1),
    )

    per_file_floor = max(1, min_per_file)
    target_size = max(rerank_top_k, per_file_floor * len(selected_files))

    by_file: dict = defaultdict(list)
    for chunk in scored_chunks:
        by_file[chunk.get("source_file")].append(chunk)

    selected = []
    seen_ids = set()

    # Pass 1: guarantee coverage from each selected file when candidates exist
    for filename in selected_files:
        for chunk in by_file.get(filename, [])[:per_file_floor]:
            cid = chunk.get("id")
            if cid and cid not in seen_ids:
                selected.append(chunk)
                seen_ids.add(cid)

    # Pass 2: fill remaining slots by global rerank score
    for chunk in scored_chunks:
        if len(selected) >= target_size:
            break
        cid = chunk.get("id")
        if cid and cid not in seen_ids:
            selected.append(chunk)
            seen_ids.add(cid)

    expanded_chunks = await anyio.to_thread.run_sync(
        partial(expand_parent_context, selected, window_size=1, user_id=user_id)
    )

    log_event(logger, "retrieve.per_file", chunk_count=len(expanded_chunks),
              selected_file_count=len(selected_files or []))
    return expanded_chunks

