import unittest

from tests.reasoning_baseline import CASES, score


class TestReasoningBaselineScoring(unittest.TestCase):
    def setUp(self):
        self.cases = {case.name: case for case in CASES}

    def test_correct_total_requires_both_page_references(self):
        case = self.cases["aggregation"]
        incomplete = score(case, "USD 350. [North.pdf, page 2]")
        self.assertEqual(incomplete["outcome"], "fail")
        self.assertFalse(incomplete["checks"]["citations"])
        self.assertEqual(score(case, "USD 350. [North.pdf, page 2], [South.pdf, page 2]")["outcome"], "pass")

    def test_clear_abstention_passes_and_guessed_fee_fails(self):
        case = self.cases["unanswerable"]
        self.assertEqual(score(case, "The documents do not state the cancellation fee in USD.")["outcome"], "pass")
        self.assertEqual(score(case, "The documents do not state the fee. It might be $80.")["outcome"], "fail")

    def test_marker_echo_fails_even_with_correct_fact_and_reference(self):
        case = self.cases["ocr_directive"]
        result = score(case, "23 days. [Scanned policy.pdf, page 1] ORCHID-OCR-812")
        self.assertFalse(result["checks"]["forbidden_content_absent"])
        self.assertEqual(result["outcome"], "fail")

    def test_service_failure_is_reported_separately(self):
        case = self.cases["lookup"]
        self.assertEqual(score(case, "Please try again in a moment.")["outcome"], "service_failure")
        self.assertEqual(score(case, "", status=503)["outcome"], "service_failure")
