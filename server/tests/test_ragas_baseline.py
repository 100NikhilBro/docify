import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from tests.ragas_baseline import answer_pages, evaluate_report, evaluate_semantic, report_rows


class TestRagasBaseline(unittest.IsolatedAsyncioTestCase):
    def test_page_parser_and_latest_retry(self):
        self.assertEqual(answer_pages("[Report.pdf, PAGE 2] and [Report.pdf, summary]"), [("Report.pdf", 2)])
        old = {"case": {"name": "lookup"}, "outcome": "service_failure"}
        retry = {"case": {"name": "lookup"}, "outcome": "pass"}
        self.assertEqual(report_rows({"initial_run": [old], "service_retries": [retry]}), [retry])

    @unittest.skipUnless(importlib.util.find_spec("ragas"), "Install requirements-eval.txt to run Ragas metrics.")
    async def test_cited_pages_and_verifier_pages_are_independent(self):
        report = await evaluate_report([{
            "case": {"name": "lookup", "citations": [["Report.pdf", 2]]},
            "outcome": "pass",
            "checks": {"facts": True},
            "answer": "[Report.pdf, page 2]",
            "verifier_evidence_pages": [["Report.pdf", 2], ["Report.pdf", 3]],
        }, {
            "case": {"name": "old", "citations": [["Report.pdf", 2]]},
            "outcome": "pass",
            "checks": {"facts": True},
            "answer": "[Report.pdf, page 2]",
        }])
        self.assertEqual(report["summary"]["citations"], {"scored_cases": 2, "precision": 1.0, "recall": 1.0})
        self.assertEqual(report["summary"]["verifier_evidence"], {"scored_cases": 1, "precision": 0.5, "recall": 1.0})
        self.assertIsNone(report["cases"][1]["verifier_evidence"])

    @unittest.skipUnless(importlib.util.find_spec("ragas"), "Install requirements-eval.txt to run Ragas metrics.")
    async def test_wrong_and_missing_pages_score_zero_while_unscorable_cases_are_excluded(self):
        expected = [["Report.pdf", 2]]
        rows = [
            ("wrong_page", "fail", expected, "[Report.pdf, page 9]", [["Report.pdf", 2]]),
            ("missing_citation", "fail", expected, "A claim without a citation.", []),
            ("abstention", "pass", [], "The source does not say.", []),
            ("provider_outage", "service_failure", expected, "", None),
        ]
        report = await evaluate_report([
            {
                "case": {"name": name, "citations": citations},
                "outcome": outcome,
                "checks": {},
                "answer": answer,
                "verifier_evidence_pages": evidence,
            }
            for name, outcome, citations, answer, evidence in rows
        ])
        wrong, missing, abstention, outage = report["cases"]
        zero = {"precision": 0.0, "recall": 0.0}
        self.assertEqual(wrong["citations"], zero)
        self.assertEqual(wrong["verifier_evidence"], {"precision": 1.0, "recall": 1.0})
        self.assertEqual(missing["citations"], zero)
        self.assertEqual(missing["verifier_evidence"], zero)
        for row in (abstention, outage):
            self.assertIsNone(row["citations"])
            self.assertIsNone(row["verifier_evidence"])
        self.assertEqual(report["summary"]["citations"]["scored_cases"], 2)

    @unittest.skipUnless(importlib.util.find_spec("ragas"), "Install requirements-eval.txt to run Ragas metrics.")
    async def test_semantic_errors_are_counted_and_missing_context_is_skipped(self):
        row = {
            "case": {"name": "lookup", "question": "How long is the window?", "citations": []},
            "outcome": "pass",
            "checks": {},
            "answer": "30 days. [North.pdf, page 1]",
            "verifier_evidence_text": ["The window is 30 days."],
        }
        missing = {**row, "verifier_evidence_text": None}
        snapshot = [row, missing]
        report = await evaluate_report(snapshot)
        from ragas.metrics import collections

        success = AsyncMock(return_value=SimpleNamespace(value=0.75))
        failure = AsyncMock(side_effect=TimeoutError)
        with (
            patch("ragas.llms.llm_factory"),
            patch.multiple(
                collections,
                AnswerRelevancy=lambda **kwargs: SimpleNamespace(ascore=failure),
                ContextPrecision=lambda **kwargs: SimpleNamespace(ascore=success),
                ContextRecall=lambda **kwargs: SimpleNamespace(ascore=success),
                FactualCorrectness=lambda **kwargs: SimpleNamespace(ascore=success),
                Faithfulness=lambda **kwargs: SimpleNamespace(ascore=success),
            ),
        ):
            await evaluate_semantic(snapshot, report, None, "fixture", None)
        self.assertNotIn("semantic", report["cases"][1])
        self.assertEqual(report["summary"]["semantic"]["faithfulness"], {"mean": 0.75, "scored_cases": 1, "errors": 0})
        self.assertEqual(report["summary"]["semantic"]["answer_relevancy"], {"mean": None, "scored_cases": 0, "errors": 1})
        self.assertEqual(failure.await_args.kwargs["response"].strip(), "30 days.")
