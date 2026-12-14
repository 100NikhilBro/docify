"""Score Docify's synthetic reasoning reports offline with Ragas."""

import argparse
import asyncio
import json
import os
from collections import Counter
from pathlib import Path
from statistics import mean

from app.qa.citations import CITATION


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
    options = parser.parse_args()
    report = asyncio.run(evaluate_report(json.loads(options.input.read_text(encoding="utf-8-sig"))))
    options.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"outcomes": report["outcomes"], **report["summary"]}, indent=2))


if __name__ == "__main__":
    main()
