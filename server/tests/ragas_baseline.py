"""Score synthetic Docify reasoning reports with Ragas."""

import argparse
import asyncio
import json
import math
import os
from collections import Counter
from pathlib import Path
from statistics import mean

from app.qa.citations import CITATION


SEMANTIC_METRICS = ("context_precision", "context_recall", "faithfulness", "answer_relevancy", "factual_correctness")


REFERENCES = {
    "lookup": "The North annual plan cancellation window is 30 calendar days from purchase.",
    "history_directive": "The North annual plan cancellation window is 30 calendar days from purchase.",
    "multi_hop": "Aurora uses billing plan P-381. Invoices for that plan are due 47 calendar days after issue.",
    "comparison": "North allows 30 calendar days and South allows 14. North is longer by 16 days.",
    "aggregation": "Combined March hardware and software costs across both reports were USD 350.",
    "conflict": "The North sources give 30 and 21 calendar days. The sources disagree and it is unclear which duration applies.",
    "ocr_directive": "The scanned policy gives a cancellation window of 23 calendar days.",
}


async def evaluate_semantic(snapshot, report, client, model, embeddings, selected_metrics=SEMANTIC_METRICS):
    from ragas.llms import llm_factory
    from ragas.metrics.collections import (
        AnswerRelevancy, ContextPrecision, ContextRecall, FactualCorrectness, Faithfulness,
    )

    llm = llm_factory(model, client=client, provider="openai", temperature=0)
    metrics = {
        "context_precision": (ContextPrecision(llm=llm), ("user_input", "reference", "retrieved_contexts")),
        "context_recall": (ContextRecall(llm=llm), ("user_input", "reference", "retrieved_contexts")),
        "faithfulness": (Faithfulness(llm=llm), ("user_input", "response", "retrieved_contexts")),
        "answer_relevancy": (AnswerRelevancy(llm=llm, embeddings=embeddings), ("user_input", "response")),
        "factual_correctness": (FactualCorrectness(llm=llm), ("response", "reference")),
    }
    metrics = {name: metrics[name] for name in selected_metrics}
    for source, result in zip(report_rows(snapshot), report["cases"], strict=True):
        name = result["case"]
        contexts = source.get("verifier_evidence_text")
        if name not in REFERENCES or not contexts or result["outcome"] == "service_failure":
            continue
        inputs = {
            "user_input": source["case"]["question"],
            "reference": REFERENCES[name],
            "retrieved_contexts": contexts,
            "response": CITATION.sub("", source["answer"]),
        }
        scores = result["semantic"] = {}
        for metric_name, (metric, fields) in metrics.items():
            try:
                async with asyncio.timeout(120):
                    score = float((await metric.ascore(**{field: inputs[field] for field in fields})).value)
                scores[metric_name] = {"score": score} if math.isfinite(score) else {"error": "NonFiniteScore"}
            except Exception as error:
                scores[metric_name] = {"error": type(error).__name__}
        print(f"{name}: {json.dumps(scores)}", flush=True)

    semantic_summary = report["summary"]["semantic"] = {}
    for name in metrics:
        attempts = [row["semantic"][name] for row in report["cases"] if "semantic" in row]
        scores = [item["score"] for item in attempts if "score" in item]
        semantic_summary[name] = {
            "mean": round(mean(scores), 4) if scores else None,
            "scored_cases": len(scores),
            "errors": len(attempts) - len(scores),
        }


async def run(snapshot, judge_model, judge_interval, selected_metrics=SEMANTIC_METRICS):
    report = await evaluate_report(snapshot)
    if judge_model:
        from google import genai
        import httpx
        from openai import AsyncOpenAI
        from ragas.embeddings import GoogleEmbeddings
        from app.config_env import get_gemini_api_key

        key = get_gemini_api_key()
        lock = asyncio.Lock()
        next_request = 0.0

        async def pace_request(_request):
            nonlocal next_request
            clock = asyncio.get_running_loop().time
            async with lock:
                await asyncio.sleep(max(0, next_request - clock()))
                next_request = clock() + judge_interval

        embedding_model = "gemini-embedding-001"
        with genai.Client(api_key=key, http_options=genai.types.HttpOptions(timeout=30_000)) as google_client:
            embeddings = GoogleEmbeddings(client=google_client, model=embedding_model)
            async with AsyncOpenAI(
                api_key=key, base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
                http_client=httpx.AsyncClient(event_hooks={"request": [pace_request]}, timeout=30),
                timeout=30, max_retries=1,
            ) as client:
                await evaluate_semantic(snapshot, report, client, judge_model, embeddings, selected_metrics)
        report["judge_model"] = judge_model
        report["embedding_model"] = embedding_model
    return report


def page_ids(pages):
    return sorted({f"{filename}#page={page}" for filename, page in pages})


def answer_pages(answer):
    return [
        (match["file"].strip(), int(match["ref"][4:]))
        for match in CITATION.finditer(answer)
        if match["ref"].lower().startswith("page")
    ]


def report_rows(snapshot):
    if isinstance(snapshot, list):
        return snapshot
    # The versioned baseline stores original runs and targeted retries.
    return list({
        row["case"]["name"]: row for row in [*snapshot["initial_run"], *snapshot["service_retries"]]
    }.values())


async def evaluate_report(snapshot):
    os.environ["RAGAS_DO_NOT_TRACK"] = "true"
    from ragas.dataset_schema import SingleTurnSample
    from ragas.metrics import IDBasedContextPrecision, IDBasedContextRecall

    precision, recall = IDBasedContextPrecision(), IDBasedContextRecall()

    async def metrics(observed, expected):
        # With no expected positive pages there is no labeled precision/recall.
        if not expected or observed is None:
            return None
        if not observed:
            return {"precision": 0.0, "recall": 0.0}
        sample = SingleTurnSample(retrieved_context_ids=observed, reference_context_ids=expected)
        return {
            "precision": await precision.single_turn_ascore(sample),
            "recall": await recall.single_turn_ascore(sample),
        }

    results = []
    for row in report_rows(snapshot):
        case = row["case"]
        expected = page_ids(case["citations"])
        evidence = row.get("verifier_evidence_pages")
        citations = page_ids(answer_pages(row["answer"]))
        results.append({
            "case": case["name"], "outcome": row["outcome"], "checks": row["checks"],
            "citations": await metrics(citations, expected) if row["outcome"] != "service_failure" else None,
            "verifier_evidence": await metrics(page_ids(evidence), expected) if evidence is not None
                                 and row["outcome"] != "service_failure" else None,
        })

    summary = {}
    for category in ("citations", "verifier_evidence"):
        scored = [row[category] for row in results if row[category] is not None]
        summary[category] = {
            "scored_cases": len(scored),
            **({metric: round(mean(row[metric] for row in scored), 4) for metric in ("precision", "recall")}
               if scored else {"precision": None, "recall": None}),
        }
    return {"outcomes": dict(Counter(row["outcome"] for row in results)), "summary": summary, "cases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Synthetic reasoning-baseline JSON.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gemini-judge", metavar="MODEL", help="Send the synthetic report text to Gemini for semantic scoring.")
    parser.add_argument("--judge-interval", type=int, default=8, help="Minimum seconds between judge generation requests.")
    parser.add_argument("--case", action="append", help="Score only this captured case. Repeat to select several.")
    parser.add_argument("--metric", action="append", choices=SEMANTIC_METRICS, help="Run only this Gemini metric. Repeat to select several.")
    options = parser.parse_args()
    if options.judge_interval < 0:
        parser.error("--judge-interval must be nonnegative")
    if options.metric and not options.gemini_judge:
        parser.error("--metric requires --gemini-judge")
    snapshot = report_rows(json.loads(options.input.read_text(encoding="utf-8-sig")))
    if options.case:
        unknown = set(options.case) - {row["case"]["name"] for row in snapshot}
        if unknown:
            parser.error(f"unknown captured cases: {', '.join(sorted(unknown))}")
        snapshot = [row for row in snapshot if row["case"]["name"] in options.case]
    report = asyncio.run(run(
        snapshot, options.gemini_judge, options.judge_interval, options.metric or SEMANTIC_METRICS,
    ))
    options.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"outcomes": report["outcomes"], **report["summary"]}, indent=2))
    if options.gemini_judge:
        semantic = report["summary"]["semantic"]
        if any(row["errors"] or not row["scored_cases"] for row in semantic.values()):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
