import importlib.util
import unittest

from tests.ragas_baseline import answer_pages, evaluate_report, report_rows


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
