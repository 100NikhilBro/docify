"""
Evidence coverage and bounded retry for comparisons.
"""

import asyncio
import re
from dataclasses import dataclass
from functools import partial

from app.agent.planner import MAX_QUERY_LENGTH
from app.logging_utils import get_logger
from app.retrieval import retrieve

logger = get_logger("docify.evidence")
_NON_SPECIFIC = frozenset("""
    about across after all also annual applies are before both between can compare compared
    comparison could different difference do does document documents each find for from give
    had has have how is its just long longer many much one only please policies policy report reports say
    source sources state tell terms than that the their them these they this those two use was
    what when where which who why will with would you your
""".split())


@dataclass
class EvidenceCoverage:
    chunks: list[dict]
    by_query: dict[str, list[dict]]
    missing_files: list[str]
    retrieval_failed: bool

    @property
    def missing_queries(self):
        return [query for query, matches in self.by_query.items() if not matches]


def _keywords(text):
    words = re.findall(r"[^\W_]+", text.casefold())
    keywords = {
        word.removesuffix("s") if len(word) > 4 and not word.endswith("ss") else word
        for word in words if len(word) > 2 and word not in _NON_SPECIFIC
    }
    if "window" in keywords:
        keywords.remove("window")
        keywords.add("period")
    return keywords


def _coverage(queries, results, selected_files, user_id):
    candidates = {}
    retrieval_failed = False
    for result in results:
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, Exception):
            logger.warning("evidence.search_failed error=%s", type(result).__name__)
            retrieval_failed = True
            continue
        for chunk in result:
            source = chunk.get("source_file")
            chunk_id = chunk.get("id")
            if source in selected_files and chunk_id and chunk.get("user_id", user_id) == user_id:
                candidates.setdefault((source, chunk_id), chunk)

    keywords_by_chunk = {key: _keywords(chunk["text"]) for key, chunk in candidates.items()}
    matched_keys = set()
    by_query = {}
    for query in queries:
        terms = _keywords(query)
        matches = [
            key for key, words in keywords_by_chunk.items()
            if terms and len(words & terms) >= min(2, len(terms))
        ]
        matched_keys.update(matches)
        by_query[query] = [candidates[key] for key in matches]
    covered_files = {source for source, _ in matched_keys}
    return EvidenceCoverage(
        chunks=[chunk for key, chunk in candidates.items() if key in matched_keys],
        by_query=by_query,
        missing_files=[filename for filename in selected_files if filename not in covered_files],
        retrieval_failed=retrieval_failed,
    )


async def gather_comparison_evidence(question, queries, *, user_id, selected_files):
    search = partial(retrieve.retrieve_chunks_async, user_id=user_id, rerank_top_k=4)
    results = await asyncio.gather(
        *(search(query, selected_files=selected_files) for query in queries),
        return_exceptions=True,
    )
    coverage = _coverage(queries, results, selected_files, user_id)
    if coverage.missing_queries or coverage.missing_files:
        focus = " ".join(coverage.missing_queries) or question
        try:
            extra = await search(focus[:MAX_QUERY_LENGTH], selected_files=coverage.missing_files or selected_files)
        except Exception as error:
            extra = error
        results.append(extra)
        coverage = _coverage(queries, results, selected_files, user_id)
    return coverage
