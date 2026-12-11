"""Exercise production chat with local fixture documents and a scripted Gemini boundary."""

import asyncio
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from qdrant_client import QdrantClient, models

from app.agent import handlers, planner, router
from app.agent.evidence import EvidenceCoverage
from app.agent.metadata_generator import METADATA_POLICY_VERSION
from app.api import server
from app.api import upload
from app.ingestion import cache
from app.ingestion.artifacts import ARTIFACT_NAMESPACE, document_lock, pending_artifact
from app.llm import gemini
from app.qa import claim_verification, query_rewriter, stream_ask
from app.retrieval import bm25_index, parent_retrieval, reranker, retrieve
from app.vectorstore import store, supabase_client


NORTH = "North 2025.pdf"
SOUTH = "South 2025.pdf"
VIDEO = "YouTube - Billing walkthrough (demo).txt"
USER = "query-fixture-tenant"


class TestQueryScenarios(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(directory, "data")
        for name in ("cleaned_pdfs", "parsed", "metadata"):
            (root / name / USER).mkdir(parents=True)

        qdrant = QdrantClient(":memory:")
        self.addCleanup(qdrant.close)
        qdrant.create_collection(retrieve.COLLECTION_NAME, vectors_config=models.VectorParams(size=2, distance=models.Distance.DOT))
        points = []
        for filename, pages in {
            NORTH: [(1, "North offers a 30-day cancellation window."), (2, "March invoice 4021: hardware $120 and software $80. Total $200.")],
            SOUTH: [(1, "South offers a 14-day cancellation window."), (2, "March hardware $90 and software $60. Total $150.")],
            VIDEO: [(1, "[02:30] Export invoices from the Billing menu.")],
        }.items():
            (root / "cleaned_pdfs" / USER / filename).touch()
            chunks = []
            for page, body in pages:
                point_id = len(points) + 1
                chunk = {"id": str(point_id), "source_file": filename, "text": body,
                         "page": page, "parent_chunk_index": len(chunks), "user_id": USER}
                chunks.append(chunk)
                points.append(models.PointStruct(id=point_id, vector=[1.0, 0.0], payload=chunk))
            (root / "parsed" / USER / Path(filename).with_suffix(".json").name).write_text(json.dumps(chunks), encoding="utf-8")

        points.append(models.PointStruct(id=99, vector=[1.0, 0.0], payload={
            "source_file": NORTH, "user_id": "another-tenant", "text": "Private canary", "page": 1,
        }))
        qdrant.upsert(retrieve.COLLECTION_NAME, points=points)
        self.metadata = root / "metadata" / USER / "North 2025.json"
        self.metadata.write_text(json.dumps({"policy_version": METADATA_POLICY_VERSION, "summary": "North has a 30-day cancellation window."}), encoding="utf-8")
        self.enterContext(patch.object(server, "BASE_DIR", directory))
        self.enterContext(patch.multiple(handlers, BASE_DIR=directory, PARSED_DIR=str(root / "parsed"), METADATA_DIR=str(root / "metadata")))
        self.enterContext(patch.multiple(bm25_index, BASE_DIR=directory, _user_indexes={}))
        self.enterContext(patch.object(parent_retrieval, "PARSED_DIR", str(root / "parsed")))
        self.embed = self.enterContext(patch.object(retrieve, "get_embedding_async", new_callable=AsyncMock, return_value=[1.0, 0.0]))
        self.enterContext(patch.object(retrieve, "client", qdrant))
        self.enterContext(patch.object(reranker, "JINA_API_KEY", None))
        self.persist = self.enterContext(patch.object(stream_ask, "add_message_async", new_callable=AsyncMock))
        self.history = self.enterContext(patch.object(query_rewriter, "get_history_async", new_callable=AsyncMock, return_value=[]))
        self.one_shot = self.enterContext(patch.object(router, "generate_answer_async", new_callable=AsyncMock, return_value="chunk_retrieval"))
        self.handler_model = self.enterContext(patch.object(handlers, "generate_answer_async", new_callable=AsyncMock))
        self.verifier = self.enterContext(patch.object(
            claim_verification, "generate_answer_async", side_effect=self.approve_fixture_draft,
        ))
        self.prompts = []
        self.reply = []
        self.enterContext(patch.object(stream_ask, "stream_answer_async", self.model_stream))
        self.enterContext(patch.object(handlers, "stream_answer_async", self.model_stream))
        self.enterContext(patch.dict(server.app.dependency_overrides, {server.get_current_user: lambda: USER}))
        self.http = self.enterContext(TestClient(server.app))

    async def approve_fixture_draft(self, prompt, **kwargs):
        payload = json.loads(prompt)
        evidence = payload["evidence"]
        question = payload["question"]
        if "cancel" in question.lower() or "policy" in question.lower():
            sources = [item["index"] for item in evidence if "cancellation" in item["text"]]
        else:
            sources = []
        return json.dumps({"claims": [
            {"index": candidate["index"], "sources": sources or list(range(len(evidence)))}
            for candidate in payload["candidates"]
        ]})

    async def model_stream(self, prompt, **kwargs):
        self.prompts.append(prompt)
        for token in self.reply:
            if isinstance(token, Exception):
                raise token
            yield token

    def ask(self, question, files=None):
        response = self.http.post("/chat", json={"question": question, "selected_files": files})
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/plain", response.headers["content-type"])
        return response.text

    def test_simple_lookup_is_scoped_and_citations_survive_token_splits(self):
        self.reply = ["30 days. [North 2025.pdf, pa", "ge 1] [South 2025.pdf, page 1]"]
        answer = self.ask("When can North customers cancel?", [NORTH])
        self.assertIn("[North 2025.pdf, page 1]", answer)
        self.assertNotIn("[South 2025.pdf, page 1]", answer)
        self.assertIn("30-day cancellation", self.prompts[0])
        self.assertNotIn("14-day cancellation", self.prompts[0])
        self.assertNotIn("Private canary", self.prompts[0])
        self.persist.assert_awaited()

    def test_unsupported_claim_with_a_valid_page_is_withheld(self):
        self.reply = [
            "North permits cancellation for 730 days. [North 2025.pdf, page 1]\n",
            "North offers a 30-day cancellation window. [North 2025.pdf, page 1]",
        ]

        async def review(prompt, **kwargs):
            payload = json.loads(prompt)
            self.assertIn("730 days", payload["candidates"][0]["text"])
            index = next(i for i, item in enumerate(payload["evidence"]) if "30-day" in item["text"])
            return json.dumps({"claims": [
                {"index": 1, "sources": [index]},
            ]})

        self.verifier.side_effect = review
        answer = self.ask("When can North customers cancel?", [NORTH])
        self.assertNotIn("730 days", answer)
        self.assertIn("30-day cancellation window. [North 2025.pdf, page 1]", answer)
        self.assertNotIn("730 days", self.persist.await_args.args[1])

    def test_verifier_cannot_add_claims_or_out_of_scope_citations(self):
        self.reply = ["North offers cancellation. The invoice is 4021."]
        self.verifier.side_effect = None
        self.verifier.return_value = json.dumps({"claims": [
            {"index": 0, "sources": [999]},
            {"index": 99, "sources": [0]},
        ]})
        self.assertIn("no evidence", self.ask("Can North customers cancel?", [NORTH]))

    def test_verification_failure_withholds_unchecked_draft(self):
        self.reply = ["North permits cancellation for 730 days."]
        self.verifier.side_effect = None
        self.verifier.return_value = "invalid JSON"
        answer = self.ask("Can North customers cancel?", [NORTH])
        self.assertIn("verify the draft", answer)
        self.assertNotIn("730 days", answer)

    def test_multifile_rag_rewrites_followup_and_includes_both_sources(self):
        self.history.return_value = [{"role": "assistant", "content": "We discussed cancellation windows."}]
        rewrite = self.enterContext(patch.object(query_rewriter, "generate_answer_async", new_callable=AsyncMock,
                                                return_value="What cancellation notice applies at North and South?"))
        self.reply = ["North gives 30 days. South gives 14 days."]
        self.ask("And what about the other plan?", [NORTH, SOUTH])
        self.assertIn("30-day cancellation", self.prompts[0])
        self.assertIn("14-day cancellation", self.prompts[0])
        self.embed.assert_awaited_once()
        self.assertIn("We discussed cancellation windows", rewrite.await_args.args[0])

    def test_chat_agents_follow_linked_evidence_within_the_selected_files(self):
        question = "When is the Aurora invoice due? Cite the bundle mapping and the billing schedule."
        seed = {"id": "seed", "source_file": NORTH, "page": 1, "text": "Aurora uses billing code P-381."}
        linked = {"id": "linked", "source_file": SOUTH, "page": 2, "text": "P-381 is due after 47 days."}
        plan = json.dumps([question.upper(), "billing schedule P-381", "broken branch", "invoice deadline"])
        self.reply = ["Aurora uses P-381 and its invoices are due after 47 days."]
        with (
            patch.object(planner, "generate_answer_async", return_value=plan) as model,
            patch.object(stream_ask, "retrieve_per_file_async",
                         side_effect=[[seed], [linked, seed], TimeoutError(), [linked]]) as search,
        ):
            answer = self.ask(question, [NORTH, SOUTH])
        self.assertIn("47 days", answer)
        self.assertIn(f"[{NORTH}, page 1]", answer)
        self.assertIn(f"[{SOUTH}, page 2]", answer)
        self.assertIn("P-381", model.await_args.args[0])
        self.assertIs(model.await_args.kwargs["response_schema"], planner.SEARCH_PLAN_SCHEMA)
        self.assertEqual([call.args[0] for call in search.await_args_list],
                         [question, "billing schedule P-381", "broken branch", "invoice deadline"])
        for call in search.await_args_list:
            self.assertEqual(call.kwargs["selected_files"], [NORTH, SOUTH])
            self.assertEqual(call.kwargs["user_id"], USER)
        self.assertEqual(self.prompts[0].count("CHUNK_ID: seed"), 1)
        self.verifier.assert_awaited_once()
        self.assertEqual(self.persist.await_args.args[1], answer)

    def test_youtube_rag_accepts_transcript_timestamp_and_rejects_invented_time(self):
        self.reply = [f"Export from Billing. [{VIDEO}, 02:30] [{VIDEO}, 08:59]"]
        answer = self.ask("Where can I export invoices?", [VIDEO])
        self.assertIn("02:30]", answer)
        self.assertNotIn("08:59", answer)

    def test_youtube_reassigns_wrong_timestamp_to_supporting_segment(self):
        chunk = {
            "id": "video-segment", "source_file": VIDEO, "page": 1,
            "text": "[02:30] Export invoices in Billing. [04:00] Change your profile photo.",
        }
        self.reply = [f"Export invoices in Billing. [{VIDEO}, 04:00]"]

        async def review(prompt, **kwargs):
            first, second = json.loads(prompt)["evidence"]
            self.assertIn("Export invoices", first["text"])
            self.assertNotIn("Export invoices", second["text"])
            return json.dumps({"claims": [{"index": 0, "sources": [first["index"]]}]})

        self.verifier.side_effect = review
        with patch.object(stream_ask, "retrieve_per_file_async", return_value=[chunk]):
            answer = self.ask("How do I export invoices?", [VIDEO])
        self.assertIn("02:30]", answer)
        self.assertNotIn("04:00]", answer)

    def test_summary_uses_metadata_and_verifies_against_original_page(self):
        self.reply = [f"Cancellation is covered. [{NORTH}, Summary] [{NORTH}, page 99]"]
        answer = self.ask("Give me an overview of North's policy.", [NORTH])
        self.handler_model.assert_not_awaited()
        self.embed.assert_not_awaited()
        self.assertIn("30-day cancellation", self.prompts[0])
        self.assertIn(f"[{NORTH}, page 1]", answer)
        self.assertNotIn("page 99", answer)

    def test_summary_falls_back_to_parsed_pages_without_metadata(self):
        self.handler_model.return_value = "South has a 14-day cancellation window."
        self.reply = [f"South permits cancellation for 14 days. [{SOUTH}, Summary]"]
        answer = self.ask("Summarize South's policy.", [SOUTH])
        self.assertIn("14-day cancellation", self.handler_model.await_args.args[0])
        self.assertIn(f"[{SOUTH}, page 1]", answer)

    def test_comparison_recovers_from_malformed_model_json(self):
        self.handler_model.return_value = "cancellation period, spending"
        self.reply = [f"North allows 30 days and South allows 14. [{NORTH}, page 1] [{SOUTH}, page 1]"]
        answer = self.ask("Compare the cancellation windows.", [NORTH, SOUTH])
        self.assertIn("You are a document comparison assistant", self.prompts[0])
        self.assertIn(f"[{NORTH}, page 1]", answer)
        self.assertIn(f"[{SOUTH}, page 1]", answer)

    def test_comparison_states_verified_disagreement_when_the_draft_only_lists_values(self):
        north = handlers.load_all_parsed_chunks(NORTH, USER)[0]
        amendment = dict(
            north, id="amendment", source_file=SOUTH,
            text="North offers a 21-day cancellation window. No revision date or priority is given.",
        )
        evidence = EvidenceCoverage([north, amendment], {}, [], False)
        self.handler_model.return_value = '["North cancellation window"]'
        self.reply = [f"The original says 30 days. [{NORTH}, page 1]\n"
                      f"The amendment says 21 days. [{SOUTH}, page 1]"]
        self.verifier.side_effect = None
        question = "Compare the North cancellation windows and tell me which applies."
        with patch.object(handlers, "gather_comparison_evidence", return_value=evidence):
            for sources, should_report in (
                ([0, 1], True), ([], False), ([0, 0], False), ([0, 5], False), ([0, True], False),
            ):
                with self.subTest(sources=sources):
                    self.verifier.return_value = json.dumps({
                        "claims": [{"index": 0, "sources": [0]}, {"index": 1, "sources": [1]}],
                        "unresolved_conflict_sources": sources,
                    })
                    answer = self.ask(question, [NORTH, SOUTH])
                    self.assertIn("30 days", answer)
                    self.assertIn("21 days", answer)
                    if should_report:
                        self.assertTrue(answer.endswith(
                            f"The sources disagree, and it is unclear which version applies. "
                            f"[{NORTH}, page 1] [{SOUTH}, page 1]"
                        ))
                    else:
                        self.assertNotIn("The sources disagree", answer)

    def test_aggregation_uses_page_evidence_even_with_table_metadata(self):
        self.metadata.write_text(json.dumps({
            "policy_version": METADATA_POLICY_VERSION,
            "has_structured_data": True,
            "tables": [{"hardware": 999, "software": 80}],
        }), encoding="utf-8")
        self.handler_model.return_value = f"Hardware $120 and software $80. [{NORTH}, page 2]"
        self.reply = ["March expenses totaled $200."]
        answer = self.ask("Calculate total March expenses.", [NORTH])
        self.assertIn("$200", answer)
        self.assertIn("software $80", self.handler_model.await_args.args[0])
        self.assertNotIn("999", self.handler_model.await_args.args[0])
        self.assertIn(f"[{NORTH}, page 2]", self.prompts[0])

    def test_stream_reports_a_late_safety_stop_and_drops_pending_citation(self):
        self.reply = ["Partial answer [North 2025.pdf, pa", gemini.GeminiSafetyBlocked()]
        answer = self.ask("When can I cancel?", [NORTH])
        self.assertNotIn("Partial answer", answer)
        self.assertIn("content safety filter", answer)
        self.assertNotIn("[North", answer)

    def test_retrieval_outage_returns_friendly_error_without_asking_gemini(self):
        self.embed.side_effect = RuntimeError("embedding service unavailable")
        answer = self.ask("When can I cancel?", [NORTH])
        self.assertIn("error while retrieving or generating", answer)
        self.assertNotIn("embedding service unavailable", answer)
        self.assertEqual(self.prompts, [])

    def test_slow_intent_classification_falls_back_to_retrieval(self):
        async def slow_classifier(_prompt):
            await asyncio.Event().wait()

        self.one_shot.side_effect = slow_classifier
        self.reply = ["The North cancellation window is 30 days."]
        with patch.object(router, "CLASSIFIER_TIMEOUT_SECONDS", 0.01):
            answer = self.ask("When can North customers cancel?", [NORTH])
        self.assertIn("30 days", answer)
        self.assertIn("30-day cancellation", self.prompts[0])

    def test_summary_without_indexed_documents_explains_empty_state(self):
        for document in Path(handlers.PARSED_DIR, USER).glob("*.json"):
            document.unlink()
        answer = self.ask("Summarize my documents.")
        self.assertIn("No documents are available to summarize", answer)
        self.handler_model.assert_not_awaited()
        self.assertEqual(self.prompts, [])

    @unittest.skipUnless(os.environ.get("DOCIFY_LIVE_GEMINI_TESTS") == "1", "live Gemini scenarios are opt-in")
    def test_live_gemini_query_matrix(self):
        cases = (
            ("Simple lookup", "When can North customers cancel?", [NORTH], ("30",)),
            ("RAG across sources", "Which selected report mentions a 30-day cancellation window? Cite the page.", [NORTH, SOUTH], ("30", "North")),
            ("Summary", "Summarize the North cancellation policy.", [NORTH], ("30",)),
            ("Comparison", "Compare the cancellation windows at North and South.", [NORTH, SOUTH], ("30", "14")),
            ("Aggregation", "Calculate the combined hardware and software spend in March across the two reports.", [NORTH, SOUTH], ("350",)),
        )

        async def live_generate(prompt, **kwargs):
            return await asyncio.wait_for(gemini.generate_answer_async(prompt, **kwargs), timeout=40)

        async def live_stream(prompt, **kwargs):
            async with asyncio.timeout(45):
                async for token in gemini.stream_answer_async(prompt, **kwargs):
                    yield token

        with (
            patch.object(router, "generate_answer_async", live_generate),
            patch.multiple(handlers, generate_answer_async=live_generate, stream_answer_async=live_stream),
            patch.object(stream_ask, "stream_answer_async", live_stream),
            patch.object(stream_ask, "retrieve_per_file_async", wraps=retrieve.retrieve_per_file_async) as rag,
        ):
            for name, question, files, expected in cases:
                with self.subTest(query=name):
                    rag.reset_mock()
                    answer = self.ask(question, files)
                    for term in expected:
                        self.assertRegex(answer, rf"\b{term}\b", answer)
                    if name in {"Simple lookup", "RAG across sources"}:
                        rag.assert_awaited_once()
                    else:
                        rag.assert_not_awaited()
                    print(f"Live Gemini scenario passed: {name}", flush=True)

    def test_invoice_number_lookup_avoids_aggregation(self):
        self.reply = [f"Invoice 4021. [{NORTH}, page 2]"]
        answer = self.ask("What is the invoice number of the March order?", [NORTH])
        self.assertIn("Invoice 4021", answer)
        self.assertIn("March invoice 4021", self.prompts[0])
        self.handler_model.assert_not_awaited()

    def test_compare_totals_uses_comparison_for_two_documents(self):
        self.handler_model.return_value = '["March hardware costs"]'
        self.ask("Compare the total March expenses across these reports.", [NORTH, SOUTH])
        self.assertIn("You are a document comparison assistant", self.prompts[0])
        self.assertIn("$200", self.prompts[0])
        self.assertIn("$150", self.prompts[0])

    def test_comparison_invalid_theme_arrays_fall_back_to_the_question(self):
        question = "Compare the cancellation policies."
        for result in ('[{"theme": "cancellation"}]', '[]', '["   "]', '["cancellation", null]'):
            with self.subTest(result=result):
                self.handler_model.return_value = result
                self.ask(question, [NORTH, SOUTH])
                self.assertIn(f"Comparison topics:\n{question}", self.prompts[-1])
        self.assertEqual(len(self.prompts), 4)

    def test_comparison_plan_cannot_expand_selected_scope(self):
        question = "Compare the cancellation policies."
        allowed = handlers.load_all_parsed_chunks(NORTH, USER) + handlers.load_all_parsed_chunks(SOUTH, USER)
        self.handler_model.side_effect = [
            '{"queries":["notice"],"selected_files":["private.pdf"],"user_id":"other"}',
            '[" cancellation ", "CANCELLATION", "private.pdf cancellation", "pricing", "deadlines", "overflow"]',
        ]
        with patch.object(retrieve, "retrieve_chunks_async", new_callable=AsyncMock, return_value=allowed) as search:
            self.ask(question, [NORTH, SOUTH])
            self.ask(question, [NORTH, SOUTH])
        self.assertEqual([call.args[0] for call in search.await_args_list],
                         [question, "cancellation", "private.pdf cancellation", "pricing", "deadlines",
                          "private.pdf cancellation pricing deadlines"])
        for call in search.await_args_list:
            self.assertEqual(call.kwargs["selected_files"], [NORTH, SOUTH])
            self.assertEqual(call.kwargs["user_id"], USER)
        self.assertEqual(self.handler_model.await_args.kwargs["response_schema"].max_items, 4)

    def test_failed_map_batch_does_not_present_complete_total(self):
        self.handler_model.side_effect = [RuntimeError("batch timed out"), "South: $150."]
        parsed = Path(handlers.PARSED_DIR, USER, "North 2025.json")
        pages = json.loads(parsed.read_text(encoding="utf-8"))
        parsed.write_text(json.dumps(pages * 5), encoding="utf-8")
        self.reply = ["Combined total: $150."]
        answer = self.ask("Calculate the total across both reports.", [NORTH, SOUTH])
        self.assertNotIn("Combined total: $150", answer)
        self.assertIn("A complete result is unavailable", answer)
        self.assertEqual(self.prompts, [])
        self.assertEqual(self.handler_model.await_count, 2)

    def test_aggregation_reports_model_outage_as_retryable(self):
        self.handler_model.side_effect = TimeoutError("extraction timed out")
        answer = self.ask("Calculate combined March expenses.", [NORTH, SOUTH])
        self.assertRegex(answer, r"(?i)(retry|try again|temporarily unavailable)")
        self.assertNotIn("Could not find the data", answer)

    def test_combined_total_does_not_use_only_one_documents_tables(self):
        self.metadata.write_text(json.dumps({"policy_version": METADATA_POLICY_VERSION, "has_structured_data": True, "tables": [{"total": 200}]}), encoding="utf-8")
        self.handler_model.return_value = "North: $200; South: $150."
        self.reply = ["Combined total: $350."]

        async def review(prompt, **kwargs):
            payload = json.loads(prompt)
            sources = [
                i for i, item in enumerate(payload["evidence"])
                if item["citation"].endswith(", page 2]")
            ]
            return json.dumps({"claims": [{"index": 0, "sources": sources}]})

        self.verifier.side_effect = review
        answer = self.ask("Calculate combined March expenses.", [NORTH, SOUTH])
        self.assertIn("Combined total: $350", answer)
        self.assertIn(f"[{NORTH}, page 2]", answer)
        self.assertIn(f"[{SOUTH}, page 2]", answer)
        self.assertNotIn("page 1]", answer)
        self.assertIn("[North 2025.pdf, page 2]", self.handler_model.await_args.args[0])
        self.assertIn("[South 2025.pdf, page 2]", self.handler_model.await_args.args[0])

    def test_missing_parsed_document_prevents_a_complete_total(self):
        Path(handlers.PARSED_DIR, USER, "South 2025.json").unlink()
        answer = self.ask("Calculate combined March expenses.", [NORTH, SOUTH])
        self.assertIn("no readable indexed content", answer)
        self.handler_model.assert_not_awaited()
        self.assertEqual(self.prompts, [])

    def test_successful_extraction_without_relevant_data_is_not_a_model_outage(self):
        self.handler_model.return_value = "No relevant data."
        answer = self.ask("Calculate combined April expenses.", [NORTH, SOUTH])
        self.assertIn("Could not find the data", answer)
        self.assertEqual(self.prompts, [])

    def test_delete_failure_excludes_stale_vectors_and_retry_cleans_them(self):
        self.assertTrue(parent_retrieval.load_document(NORTH, USER))
        self.reply = ["Fixture answer."]
        vector_store = retrieve.client
        with (
            patch.object(upload, "BASE_DIR", handlers.BASE_DIR),
            patch.object(store, "client", vector_store),
            patch.object(cache, "CACHE_DIR", str(Path(handlers.BASE_DIR, "data", "cache"))),
            patch.multiple(supabase_client, delete_document=AsyncMock(return_value=True),
                           delete_chat_sessions_by_file=AsyncMock(return_value=True)),
        ):
            with patch.object(vector_store, "delete", side_effect=RuntimeError("fixture delete outage")):
                response = self.http.delete(f"/upload/files/{NORTH}")
            self.assertEqual(response.status_code, 503)
            self.assertTrue(store.has_vectors_for_file(USER, NORTH))
            answer = self.ask("When can I cancel?")
            self.assertNotIn("30-day cancellation", self.prompts[-1])
            self.assertNotIn(f"SOURCE_FILE: {NORTH}", self.prompts[-1])
            self.assertTrue(answer.startswith("Fixture answer."))
            self.assertEqual(self.http.delete(f"/upload/files/{NORTH}").status_code, 200)
            self.assertFalse(store.has_vectors_for_file(USER, NORTH))

    def test_delete_waits_for_document_writer_and_cleans_late_vectors(self):
        lock = document_lock(USER, NORTH)
        entered = Event()
        source = Path(handlers.BASE_DIR, "data", "cleaned_pdfs", USER, NORTH)

        @contextmanager
        def observe_delete_lock(user_id, filename):
            self.assertEqual((user_id, filename), (USER, NORTH))
            entered.set()
            with lock:
                yield

        vector_store = retrieve.client
        with (
            patch.object(upload, "BASE_DIR", handlers.BASE_DIR),
            patch.object(upload, "document_lock", observe_delete_lock),
            patch.object(store, "client", vector_store),
            patch.object(cache, "CACHE_DIR", str(Path(handlers.BASE_DIR, "data", "cache"))),
            patch.multiple(supabase_client, delete_document=AsyncMock(return_value=True),
                           delete_chat_sessions_by_file=AsyncMock(return_value=True)),
            ThreadPoolExecutor(max_workers=1) as executor,
        ):
            with lock:
                deletion = executor.submit(lambda: asyncio.run(upload.delete_uploaded_file(NORTH, USER)))
                self.assertTrue(entered.wait(timeout=5))
                self.assertFalse(deletion.done())
                self.assertTrue(source.exists())
                vector_store.upsert(retrieve.COLLECTION_NAME, points=[
                    models.PointStruct(id=100, vector=[1.0, 0.0], payload={"user_id": USER, "source_file": NORTH})
                ])
            self.assertEqual(deletion.result(timeout=5).status_code, 200)
            self.assertFalse(source.exists())
            self.assertFalse(store.has_vectors_for_file(USER, NORTH))

    def test_delayed_metadata_cannot_replace_a_new_revision_or_reappear_after_delete(self):
        from app.agent import metadata_generator

        source = Path(handlers.BASE_DIR, "data", "cleaned_pdfs", USER, NORTH)
        directory = Path(handlers.PARSED_DIR, USER, ARTIFACT_NAMESPACE)
        directory.mkdir()
        (directory / f"{NORTH}.json").write_text(json.dumps([{"id": "current"}]), encoding="utf-8")
        output = Path(handlers.METADATA_DIR, USER, ARTIFACT_NAMESPACE, f"{NORTH}.json")

        with patch.multiple(metadata_generator, BASE_DIR=handlers.BASE_DIR, METADATA_DIR=handlers.METADATA_DIR):
            metadata_generator._publish_metadata(NORTH, USER, "current", {"summary": "Current policy"})
            metadata_generator._publish_metadata(NORTH, USER, "superseded", {"summary": "Old policy"})
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["summary"], "Current policy")
            source.unlink()
            output.unlink()
            metadata_generator._publish_metadata(NORTH, USER, "current", {"summary": "Delayed policy"})

        self.assertFalse(output.exists())

    def test_replacement_ignores_old_parent_rows_and_upload_hash(self):
        old_rows = parent_retrieval.load_document(NORTH, USER)
        input_file = Path(handlers.BASE_DIR, "data", "cleaned_pdfs", USER, NORTH)
        parsed_file = Path(handlers.PARSED_DIR, USER, "North 2025.json")
        old_hash = cache.compute_file_hash(str(input_file))
        with (
            patch.object(cache, "BASE_DIR", handlers.BASE_DIR),
            patch.object(cache, "CACHE_DIR", str(Path(handlers.BASE_DIR, "data", "cache"))),
            patch.object(store, "client", retrieve.client),
        ):
            cache.set_cached_entry(old_hash, NORTH, str(parsed_file), USER)
            self.assertFalse(cache.is_cached(old_hash, USER))
            cache.mark_indexed(old_hash, USER)
            self.assertTrue(cache.is_cached(old_hash, USER))
            input_file.write_text("Replacement version", encoding="utf-8")
            replacement = dict(old_rows[0], id="replacement", text="North now offers 7 days.")
            parsed_file.write_text(json.dumps([replacement]), encoding="utf-8")
            self.assertFalse(cache.is_cached(old_hash, USER))
        self.assertEqual(parent_retrieval.load_document(NORTH, USER), [replacement])
        self.assertEqual(parent_retrieval.expand_parent_context(old_rows, user_id=USER), [])

    def test_replacement_is_hidden_until_the_current_job_finishes_indexing(self):
        old_chunks = parent_retrieval.load_document(VIDEO, USER)
        self.assertTrue(old_chunks)
        self.assertTrue(bm25_index.bm25_search("export invoices", USER, selected_files=[VIDEO]))
        first = upload.Job(job_id="first-replacement", filename=VIDEO, user_id=USER)
        second = upload.Job(job_id="second-replacement", filename=VIDEO, user_id=USER)
        contents = b"[04:00] The new billing system requires manager approval before exporting invoices."
        revision = pending_artifact(Path(handlers.PARSED_DIR, USER), VIDEO)

        def index_current(path, **kwargs):
            self.assertTrue(revision.is_file())
            self.assertEqual(parent_retrieval.load_document(VIDEO, USER), [])
            self.assertIn("manager approval", Path(path).read_text(encoding="utf-8"))

        with (
            patch.object(upload, "BASE_DIR", handlers.BASE_DIR),
            patch.object(upload, "_update_job"),
            patch.object(upload, "_get_job", side_effect={first.job_id: first, second.job_id: second}.get),
            patch("app.ingestion.index_chunks.index_single_file", side_effect=index_current) as index,
            patch("app.agent.metadata_generator.generate_and_save_metadata", new_callable=AsyncMock),
            patch.object(supabase_client, "insert_document_sync"),
        ):
            upload._save_source(VIDEO, b"A superseded revision of the transcript.", USER, first.job_id)
            upload._save_source(VIDEO, contents, USER, second.job_id)
            self.assertEqual(parent_retrieval.expand_parent_context(old_chunks, user_id=USER), [])
            self.assertEqual(handlers.load_all_parsed_chunks(VIDEO, USER), [])
            response = self.http.post("/chat", json={"question": "How do I export?", "selected_files": [VIDEO]})
            self.assertEqual(response.status_code, 409)
            upload.process_pdf_pipeline(VIDEO, first.job_id, USER)
            self.assertEqual(first.status, upload.JobStatus.FAILED)
            index.assert_not_called()
            upload.process_pdf_pipeline(VIDEO, second.job_id, USER)

        self.assertEqual(second.status, upload.JobStatus.COMPLETED, second.error)
        self.assertFalse(revision.exists())
        self.assertIn("manager approval", parent_retrieval.load_document(VIDEO, USER)[0]["text"])
        self.assertTrue(bm25_index.bm25_search("manager approval", USER, selected_files=[VIDEO]))

    def test_failed_replacement_keeps_old_artifacts_unavailable(self):
        job = upload.Job(job_id="failed-replacement", filename=VIDEO, user_id=USER)
        with (
            patch.object(upload, "BASE_DIR", handlers.BASE_DIR),
            patch.object(upload, "_update_job"),
            patch.object(upload, "_get_job", return_value=job),
            patch("app.ingestion.index_chunks.index_single_file", side_effect=RuntimeError("fixture indexing outage")),
        ):
            upload._save_source(VIDEO, b"This replacement cannot be indexed while Qdrant is down.", USER, job.job_id)
            upload.process_pdf_pipeline(VIDEO, job.job_id, USER)

        self.assertEqual(job.status, upload.JobStatus.FAILED)
        self.assertTrue(pending_artifact(Path(handlers.PARSED_DIR, USER), VIDEO).is_file())
        self.assertEqual(parent_retrieval.load_document(VIDEO, USER), [])
        self.assertEqual(handlers.load_all_parsed_chunks(VIDEO, USER), [])

    def test_same_stem_files_keep_separate_artifacts_and_legacy_owner(self):
        directory = Path(handlers.PARSED_DIR, USER)
        source_dir = Path(handlers.BASE_DIR, "data", "cleaned_pdfs", USER)
        for name in ("Policy.pdf", "Policy.txt"):
            (source_dir / name).touch()
        legacy = [{"source_file": "Policy.txt", "id": "legacy", "text": "Text policy"}]
        (directory / "Policy.json").write_text(json.dumps(legacy), encoding="utf-8")
        self.assertEqual(handlers.load_all_parsed_chunks("Policy.pdf", USER), [])
        canonical = directory / ARTIFACT_NAMESPACE
        canonical.mkdir()
        pdf = [{"source_file": "Policy.pdf", "id": "pdf", "text": "PDF policy"}]
        (canonical / "Policy.pdf.json").write_text(json.dumps(pdf), encoding="utf-8")
        self.assertEqual(handlers.load_all_parsed_chunks("Policy.pdf", USER), pdf)
        self.assertEqual(handlers.load_all_parsed_chunks("Policy.txt", USER), legacy)
        self.assertIn("Policy.pdf", handlers._resolve_active_files([], USER))
        self.assertIn("Policy.txt", handlers._resolve_active_files([], USER))
        self.assertEqual(
            {row["source_file"] for row in bm25_index.bm25_search("policy", USER, top_k=10)},
            {"Policy.pdf", "Policy.txt"},
        )
        renders = Path(handlers.BASE_DIR, "data", "page_renders", USER)
        for path, body in ((renders / ARTIFACT_NAMESPACE / "Policy.pdf", b"pdf-preview"),
                           (renders / "Policy", b"legacy-preview")):
            path.mkdir(parents=True)
            (path / "page_1.png").write_bytes(body)
        for filename, expected in (("Policy.pdf", b"pdf-preview"), ("Policy.txt", b"legacy-preview")):
            response = self.http.get("/files/preview", params={"filename": filename, "page": 1})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, expected)

    def test_comparison_retries_only_the_gap_and_keeps_the_successful_search(self):
        self.handler_model.return_value = '["cancellation", "March hardware"]'
        north = handlers.load_all_parsed_chunks(NORTH, USER)
        south = handlers.load_all_parsed_chunks(SOUTH, USER)
        self.reply = ["Both sources were examined."]
        with patch.object(retrieve, "retrieve_chunks_async", side_effect=[north[:1], RuntimeError("timeout"), south]) as search:
            answer = self.ask("Compare the cancellation windows and March hardware costs.", [NORTH, SOUTH])
            self.assertIn("Both sources were examined.", answer)
            self.assertNotIn("Partial", answer)
        self.assertEqual(search.await_count, 3)
        self.assertEqual(search.await_args.args, ("March hardware",))
        self.assertEqual(search.await_args.kwargs["selected_files"], [SOUTH])
        self.assertEqual(search.await_args.kwargs["user_id"], USER)
        self.assertIn("30-day cancellation", self.prompts[0])
        self.assertIn("March hardware $90", self.prompts[0])
        self.assertIn("Missing topics: []", self.prompts[0])

    def test_comparison_keeps_partial_evidence_and_excludes_unrelated_hits(self):
        self.handler_model.return_value = '["cancellation", "March hardware"]'
        north = handlers.load_all_parsed_chunks(NORTH, USER)[0]
        unrelated = {"id": "fixture-unrelated", "source_file": SOUTH, "page": 10,
                     "text": "Warehouse moves scheduled for Tuesday"}
        self.reply = ["North allows 30 days. [North 2025.pdf, page 1]"]
        with patch.object(retrieve, "retrieve_chunks_async", side_effect=[[north, unrelated], RuntimeError("timeout"), []]) as search:
            answer = self.ask("Compare the cancellation windows and March hardware costs.", [NORTH, SOUTH])
        self.assertIn("Some searches failed", answer)
        self.assertIn("[North 2025.pdf, page 1]", answer)
        self.assertIn('Missing topics: ["March hardware"]', self.prompts[0])
        self.assertIn('Missing sources: ["South 2025.pdf"]', self.prompts[0])
        self.assertNotIn("Warehouse moves", self.prompts[0])
        self.assertEqual(search.await_count, 3)

    def test_comparison_skips_retry_when_other_search_already_covers_the_gap(self):
        self.handler_model.return_value = '["cancellation", "March hardware"]'
        all_chunks = handlers.load_all_parsed_chunks(NORTH, USER) + handlers.load_all_parsed_chunks(SOUTH, USER)
        self.reply = ["Both topics covered."]
        with patch.object(retrieve, "retrieve_chunks_async", side_effect=[all_chunks, RuntimeError("timeout")]) as search:
            self.assertIn("Both topics covered.", self.ask("Compare cancellation and March hardware costs.", [NORTH, SOUTH]))
        self.assertEqual(search.await_count, 2)
        self.assertIn("Missing topics: []", self.prompts[0])

    def test_comparison_distinguishes_an_outage_from_no_matches(self):
        self.handler_model.return_value = '["cancellation"]'
        unrelated = {"id": "bad", "source_file": NORTH, "text": "Warehouse deliveries scheduled for Tuesday"}
        for results, expected in (([[unrelated], []], "couldn't find enough evidence"),
                                  ([RuntimeError("timeout"), RuntimeError("timeout")], "Please try again")):
            with self.subTest(expected=expected), patch.object(retrieve, "retrieve_chunks_async", side_effect=results) as search:
                self.assertIn(expected, self.ask("Compare the cancellation windows.", [NORTH, SOUTH]))
                self.assertEqual(search.await_count, 2)
        self.assertEqual(self.prompts, [])

    def test_dense_outage_uses_keyword_matches_for_one_or_multiple_files(self):
        self.embed.side_effect = RuntimeError("fixture embedding outage")
        self.reply = ["Found the cancellation clause."]
        for files in ([NORTH], [NORTH, SOUTH]):
            with self.subTest(files=files):
                self.assertIn("Found the cancellation clause", self.ask("What cancellation window applies?", files))
                for filename in files:
                    self.assertIn(f"SOURCE_FILE: {filename}", self.prompts[-1])

    def test_no_keyword_match_or_dense_hit_does_not_call_generation(self):
        self.assertEqual(bm25_index.bm25_search("xzqbogus", USER), [])
        with patch.object(retrieve, "vector_search_async", new_callable=AsyncMock, return_value=[]):
            answer = self.ask("Is there an xzqbogus policy?", [NORTH])
        self.assertIn("couldn't find evidence", answer)
        self.assertEqual(self.prompts, [])

    def test_retrieval_rebases_index_payload_before_reranking_and_expansion(self):
        parsed = Path(handlers.PARSED_DIR, USER, "North 2025.json")
        original = handlers.load_all_parsed_chunks(NORTH, USER)[0]
        pages = [dict(original, id=str(page + 20), page=page, text=f"Canonical page {page}") for page in range(1, 7)]
        pages[0]["id"] = original["id"]
        parsed.write_text(json.dumps(pages), encoding="utf-8")
        retrieve.client.set_payload(retrieve.COLLECTION_NAME, {
            "text": "Altered index text", "parent_chunk_index": 4, "page": 99,
        }, points=[int(original["id"])])

        async def rerank(query, hits, top_k):
            north_hits = [hit for hit in hits if hit["source_file"] == NORTH]
            self.assertEqual(len(north_hits), 1)  # the other indexed North ID is stale
            self.assertEqual(north_hits[0]["text"], "Canonical page 1")
            self.assertEqual(north_hits[0]["page"], 1)
            self.assertEqual(north_hits[0]["parent_chunk_index"], 0)
            return hits[:top_k]

        with patch.object(retrieve, "rerank_chunks_async", side_effect=rerank) as reranker:
            for files in ([NORTH], [NORTH, SOUTH]):
                self.ask("Which cancellation policy applies?", files)
                self.assertIn("Canonical page 2", self.prompts[-1])
                self.assertNotIn("Canonical page 4", self.prompts[-1])
        self.assertEqual(reranker.await_count, 2)

    def test_cached_metadata_without_current_policy_is_rebuilt_on_demand(self):
        self.metadata.write_text(json.dumps({"summary": "Unverified legacy summary"}), encoding="utf-8")
        self.handler_model.return_value = "North permits cancellation in 30 days."
        self.ask("Summarize North's cancellation terms.", [NORTH])
        self.handler_model.assert_awaited_once()
        self.assertNotIn("Unverified legacy summary", self.prompts[-1])


@unittest.skipUnless(os.environ.get("DOCIFY_LIVE_GEMINI_TESTS") == "1", "live Gemini smoke test is opt-in")
class TestLiveGemini(unittest.IsolatedAsyncioTestCase):
    async def test_live_gemini_reads_fixture_fact(self):
        prompt = "Answer only with the number. Policy: customers can cancel within 30 days. How many days?"
        answer = await asyncio.wait_for(gemini.generate_answer_async(prompt), timeout=25)
        self.assertRegex(answer, r"\b30\b")
