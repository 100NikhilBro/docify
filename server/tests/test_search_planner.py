import json
import unittest
from unittest.mock import AsyncMock, patch

from app.agent import agentic_qa, planner
from app.llm.gemini import GeminiSafetyBlocked


class TestSearchPlanner(unittest.TestCase):
    def test_invalid_plans_fall_back_to_the_original_question(self):
        question = "When is the invoice due?"
        for raw in (None, "", "not JSON", "null", "[]", '"invoice"', '["invoice", 42]', '["  "]',
                    '["invoice\\u0000due"]', json.dumps(["x" * 513]), "[" * 2000 + "]" * 2000,
                    '{"queries":["invoice"],"selected_files":["private.pdf"],"user_id":"other"}'):
            with self.subTest(raw=raw):
                self.assertEqual(planner.parse_search_plan(raw, question), [question])

    def test_unique_limit_applies_after_normalization(self):
        raw = json.dumps(["  Invoice   date  ", "invoice date", "ＩＮＶＯＩＣＥ DATE", "Cancellation", " Renewal ", "Fees", "Surplus"])
        self.assertEqual(planner.parse_search_plan(raw, "original"), ["Invoice date", "Cancellation", "Renewal", "Fees"])
        self.assertEqual(planner.SEARCH_PLAN_SCHEMA.max_items, 4)



class TestAgentEvidence(unittest.IsolatedAsyncioTestCase):
    async def test_plan_outage_preserves_seed(self):
        seed = [{"id": "1", "source_file": "Allowed.pdf", "text": "Evidence"}]
        search = AsyncMock(return_value=seed)
        with patch.object(planner, "generate_answer_async", side_effect=TimeoutError):
            result = await agentic_qa.retrieve_agent_evidence(
                "question", user_id="owner", selected_files=["Allowed.pdf"], search=search,
            )
        self.assertEqual(result, seed)
        search.assert_awaited_once_with("question", user_id="owner", selected_files=["Allowed.pdf"])

    async def test_all_searches_failed_propagates_outage(self):
        search = AsyncMock(side_effect=TimeoutError)
        with patch.object(planner, "generate_answer_async", return_value='["deadline"]'):
            with self.assertRaises(TimeoutError):
                await agentic_qa.retrieve_agent_evidence(
                    "question", user_id="owner", selected_files=["Allowed.pdf"], search=search,
                )

    async def test_planner_safety_stop_propagates(self):
        search = AsyncMock(return_value=[])
        with patch.object(planner, "generate_answer_async", side_effect=GeminiSafetyBlocked):
            with self.assertRaises(GeminiSafetyBlocked):
                await agentic_qa.retrieve_agent_evidence(
                    "question", user_id="owner", selected_files=["Allowed.pdf"], search=search,
                )
        search.assert_awaited_once()
