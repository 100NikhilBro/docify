import json
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from app.api import server
from app.memory import memory
from app.qa import stream_ask
from app.vectorstore import supabase_client as storage


class TestProductionChatPersistence(unittest.TestCase):
    def setUp(self):
        self.session_id = str(uuid4())
        self.turn = []
        self.outage = None
        self.write_attempts = 0
        self.session = {"id": self.session_id, "user_id": "owner", "title": "Fixture"}
        self.enterContext(patch.dict("os.environ", {"NODE_ENV": "production"}))
        self.enterContext(patch.multiple(
            storage, SUPABASE_URL="https://storage.invalid", SUPABASE_KEY="sb_secret_fixture",
            _local_sessions=[], _local_messages=[],
        ))
        self.enterContext(patch.object(memory, "_local_history", {}))
        self.enterContext(patch.dict(server.app.dependency_overrides, {server.get_current_user: lambda: "owner"}))
        self.enterContext(patch.object(stream_ask, "classify_query", new_callable=AsyncMock, return_value="chunk_retrieval"))
        self.enterContext(patch.object(stream_ask, "retrieve_per_file_async", new_callable=AsyncMock, return_value=[]))
        async_client = httpx.AsyncClient
        transport = httpx.MockTransport(self.respond)
        self.enterContext(patch.object(storage.httpx, "AsyncClient", side_effect=lambda **kw: async_client(transport=transport, **kw)))
        self.client = self.enterContext(TestClient(server.app))

    def respond(self, request):
        self.assertEqual(request.headers["apikey"], "sb_secret_fixture")
        self.assertNotIn("Authorization", request.headers)
        table = request.url.path.rsplit("/", 1)[-1]
        if self.outage == (request.method, table):
            return httpx.Response(503, json={"message": "fixture outage"})
        if table == "chat_sessions":
            return httpx.Response(201 if request.method == "POST" else 200, json=[self.session])
        if table == "chat_messages":
            if request.method == "GET":
                return httpx.Response(200, json=self.turn)
            self.write_attempts += 1
            data = json.loads(request.content)
            self.assertEqual([message["role"] for message in data], ["user", "assistant"])
            self.assertTrue(all(message["session_id"] == self.session_id for message in data))
            self.assertTrue(all(message["user_id"] == "owner" for message in data))
            self.assertLess(data[0]["created_at"], data[1]["created_at"])
            self.turn.extend(data)
            return httpx.Response(201, json=data)
        self.fail(f"Unexpected table {table}")

    def test_committed_turn_is_read_after_local_state_is_discarded(self):
        response = self.client.post("/chat", json={"question": "Hello", "session_id": self.session_id})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.write_attempts, 1)
        with patch.multiple(storage, _local_sessions=[], _local_messages=[]), patch.object(memory, "_local_history", {}):
            messages = self.client.get(f"/chat/sessions/{self.session_id}/messages").json()
        self.assertEqual([message["content"] for message in messages], ["Hello", response.text])
        self.assertEqual(storage._local_messages, [])
        self.assertEqual(memory._local_history, {})

    def test_write_failure_returns_503_then_recovers_without_restart(self):
        self.outage = ("POST", "chat_messages")
        request = {"question": "Hello", "session_id": self.session_id}
        failed = self.client.post("/chat", json=request)
        self.assertEqual(failed.status_code, 503)
        self.assertEqual(failed.json()["detail"], storage.CHAT_STORAGE_UNAVAILABLE)
        self.assertEqual(self.turn, [])
        self.assertEqual(storage._local_messages, [])
        self.assertEqual(memory._local_history, {})
        self.outage = None
        self.assertEqual(self.client.post("/chat", json=request).status_code, 200)
        self.assertEqual(len(self.turn), 2)

    def test_session_list_create_and_history_reads_surface_outages(self):
        for method, table, path, body in (
            ("GET", "chat_sessions", "/chat/sessions", {}),
            ("POST", "chat_sessions", "/chat/sessions", {"title": "Fixture"}),
            ("GET", "chat_messages", f"/chat/sessions/{self.session_id}/messages", {}),
            ("GET", "chat_messages", "/chat", {"question": "Hello", "session_id": self.session_id}),
        ):
            with self.subTest(path=path, method=method):
                self.outage = (method, table)
                response = self.client.request("POST" if body else "GET", path, json=body)
                self.assertEqual(response.status_code, 503)
        self.assertEqual(storage._local_sessions, [])
        self.assertEqual(storage._local_messages, [])
        self.assertEqual(self.write_attempts, 0)

    def test_missing_settings_and_session_cannot_switch_production_to_memory(self):
        with patch.multiple(storage, SUPABASE_URL=None, SUPABASE_KEY=None):
            self.assertEqual(self.client.get("/chat/sessions").status_code, 503)
            self.assertEqual(self.client.post("/chat/sessions", json={"title": "Fixture"}).status_code, 503)
            self.assertEqual(self.client.post("/chat", json={"question": "Hello"}).status_code, 422)
        self.assertEqual(storage._local_sessions, [])
        self.assertEqual(memory._local_history, {})
