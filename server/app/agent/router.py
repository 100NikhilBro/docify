"""
Query Intent Router — Phase B of Multi-Tier RAG.

Classifies incoming user queries into retrieval and specialist routes:
  - chunk_retrieval:    Specific fact/detail lookup (existing hybrid RAG)
  - document_summary:   High-level summary or overview
  - aggregation:        Mathematical calculation, counting, totaling
  - comparison:         Compare or contrast multiple documents
  - agent_retrieval:    Follow links between evidence for a multi-step question

Uses rule-based keyword matching first (zero latency, no LLM call).
Falls back to a lightweight LLM classification only for ambiguous queries.
"""

import asyncio
import re
from typing import Literal

from app.llm.gemini import GeminiSafetyBlocked, generate_answer_async
from app.logging_utils import get_logger, log_exception

logger = get_logger("docify.router")
CLASSIFIER_TIMEOUT_SECONDS = 8


QueryIntent = Literal[
    "chunk_retrieval",
    "document_summary",
    "aggregation",
    "comparison",
    "agent_retrieval",
]


# ── Rule-based keyword sets (fast path, no LLM call needed) ──────────

_SUMMARY_KEYWORDS = frozenset([
    "summarize", "summary", "overview", "what is this about",
    "what does this document", "describe the document", "main points",
    "key points", "gist", "tldr", "tl;dr", "what is this paper",
    "give me a summary", "explain the document", "what are the key",
    "main themes", "high level", "high-level", "brief overview",
    "document overview", "overall description",
])

_AGGREGATION_KEYWORDS = frozenset([
    "total", "sum", "average", "count", "how many", "calculate",
    "add up", "aggregate", "tally", "overall cost", "grand total",
    "how much", "expenditure", "net", "gross", "list all",
    "enumerate all", "count the", "number of",
])

_COMPARISON_KEYWORDS = frozenset([
    "compare", "comparison", "difference between", "contrast",
    "versus", " vs ", "similarities", "how do they differ",
    "which is better", "both documents", "differences",
])

_IDENTIFIER_LOOKUP = re.compile(
    r"\b(?:what\s+(?:is|was)|find|show(?:\s+me)?|give\s+me)\s+"
    r"(?:the\s+)?(?:invoice|order|account|contract|reference|tracking|serial)\s+"
    r"(?:number|id)\b"
)

_LINKED_CITATIONS = re.compile(r"\bcite\b[^.!?\n]+\band\b[^.!?\n]+")


async def classify_query(
    question: str,
    active_files: list,
) -> QueryIntent:
    """
    Classify user query into a retrieval tier.

    Args:
        question: The (possibly rewritten) user query.
        active_files: List of selected filenames in the current chat.

    Returns:
        One of the QueryIntent literal values.
    """
    q = question.lower()

    # ── Fast path: rule-based heuristics ─────────────────────────────
    if len(active_files) > 1 and any(kw in q for kw in _COMPARISON_KEYWORDS):
        logger.info("classify.rule comparison")
        return "comparison"

    if any(kw in q for kw in _SUMMARY_KEYWORDS):
        logger.info("classify.rule document_summary")
        return "document_summary"

    if _IDENTIFIER_LOOKUP.search(q):
        logger.info("classify.rule identifier_lookup")
        return "chunk_retrieval"

    if any(kw in q for kw in _AGGREGATION_KEYWORDS):
        logger.info("classify.rule aggregation")
        return "aggregation"

    if len(active_files) > 1 and _LINKED_CITATIONS.search(q):
        logger.info("classify.rule agent_retrieval")
        return "agent_retrieval"

    # ── Slow path: LLM fallback for ambiguous queries ────────────────
    prompt = (
        "Classify this user query about PDF documents into exactly one category:\n"
        "- chunk_retrieval: specific fact, detail, definition, or page-level lookup\n"
        "- document_summary: high-level overview, summary, or global description\n"
        "- aggregation: mathematical calculation, counting, totaling across the document\n"
        "- comparison: compare or contrast two or more documents\n\n"
        "- agent_retrieval: answer requires finding a fact and following its link to another "
        "piece of evidence. Use chunk_retrieval for direct lookups, even across documents.\n"
        f"Active documents: {', '.join(active_files) if active_files else 'none selected'}\n"
        f"Query: {question}\n\n"
        "Respond with ONLY the category label, nothing else."
    )

    try:
        raw = await asyncio.wait_for(generate_answer_async(prompt), timeout=CLASSIFIER_TIMEOUT_SECONDS)
        result = (raw or "").strip().lower()
        valid = {"chunk_retrieval", "document_summary", "aggregation", "comparison", "agent_retrieval"}
        intent = result if result in valid else "chunk_retrieval"
        logger.info("classify.llm raw=%r intent=%s", (raw or "")[:80], intent)
        return intent
    except GeminiSafetyBlocked:
        raise
    except TimeoutError:
        logger.warning("classify.timeout; using chunk retrieval")
        return "chunk_retrieval"
    except Exception as e:
        log_exception(logger, "classify.llm", e)
        return "chunk_retrieval"
