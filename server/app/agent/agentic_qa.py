"""Bounded multi-query evidence retrieval for document chat."""

import asyncio
import unicodedata
from functools import partial

from app.agent.planner import MAX_SEARCH_QUERIES, generate_search_queries
from app.llm.gemini import GeminiSafetyBlocked
from app.logging_utils import get_logger

logger = get_logger("docify.agent")


def _query_key(query):
    return unicodedata.normalize("NFKC", " ".join(query.split())).casefold()


async def retrieve_agent_evidence(question, *, user_id, selected_files, search):
    """Keep the original search and expand it with at most three distinct searches."""
    scoped_search = partial(search, user_id=user_id, selected_files=selected_files)
    try:
        seed = await scoped_search(question)
        seed_failure = None
    except Exception as error:
        seed = []
        seed_failure = error
        logger.warning("agent.seed_failed error=%s", type(error).__name__)

    try:
        plan = await generate_search_queries(question, seed)
    except GeminiSafetyBlocked:
        raise
    except Exception as error:
        logger.warning("agent.plan_failed error=%s", type(error).__name__)
        plan = []

    original_key = _query_key(question)
    queries = [query for query in plan if _query_key(query) != original_key][:MAX_SEARCH_QUERIES - 1]
    results = await asyncio.gather(
        *(scoped_search(query, rerank_top_k=4) for query in queries),
        return_exceptions=True,
    )
    evidence = {(chunk["source_file"], chunk["id"]): chunk for chunk in seed}
    failure = seed_failure
    for result in results:
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, Exception):
            logger.warning("agent.search_failed error=%s", type(result).__name__)
            failure = failure or result
            continue
        for chunk in result[:4]:
            evidence.setdefault((chunk["source_file"], chunk["id"]), chunk)

    if not evidence and failure:
        raise failure
    return list(evidence.values())
