import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app import config_env
from app.api import auth, server
from app.qa import query_rewriter, stream_ask
from app.vectorstore import supabase_client as sessions


class TestSessionOwnership(unittest.TestCase):
    def test_follow_up_rewrite_uses_only_the_selected_session_history(self):
        with (
            patch.dict(os.environ, {"NODE_ENV": "test", "ALLOW_MOCK_AUTH": "true"}),
            patch.multiple(sessions, SUPABASE_URL=None, SUPABASE_KEY=None, _local_sessions=[], _local_messages=[]),
            patch.object(stream_ask, "classify_query", new_callable=AsyncMock, return_value="retrieval"),
            patch.object(stream_ask, "retrieve_per_file_async", new_callable=AsyncMock, return_value=[]) as retrieve,
            patch.object(query_rewriter, "generate_answer_async", new_callable=AsyncMock) as rewrite,
            TestClient(server.app) as client,
        ):
            headers = {"Authorization": "Bearer mock_owner"}
            first_topic = "How many days does the Atlas warranty last?"
            second_topic = "How many days does the Cedar warranty last?"
            follow_up = "When does it start?"
            for topic in (first_topic, second_topic):
                created = client.post("/chat/sessions", headers=headers, json={"title": topic})
                self.assertEqual(created.status_code, 200)
                session_id = created.json()["id"]
                initial = client.post("/chat", headers=headers, json={"session_id": session_id, "question": topic})
                self.assertEqual(initial.status_code, 200)
                rewrite.assert_not_awaited()
                rewritten = f"When does the {'Atlas' if topic == first_topic else 'Cedar'} warranty start?"
                rewrite.return_value = rewritten
                response = client.post(
                    "/chat", headers={**headers, "Accept": "application/x-ndjson"},
                    json={"session_id": session_id, "question": follow_up},
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(json.loads(response.text.splitlines()[-1])["type"], "done")
                rewrite.assert_awaited_once()
                prompt = rewrite.await_args.args[0]
                self.assertIn(topic, prompt)
                self.assertIn(follow_up, prompt)
                self.assertNotIn(second_topic if topic == first_topic else first_topic, prompt)
                self.assertEqual(retrieve.await_args.args[0], rewritten)
                history = client.get(f"/chat/sessions/{session_id}/messages", headers=headers)
                self.assertEqual(history.status_code, 200)
                self.assertEqual([row["content"] for row in history.json() if row["role"] == "user"], [topic, follow_up])
                rewrite.reset_mock()

    def test_only_the_owner_can_read_and_append_to_a_session(self):
        calls = []

        async def stream(question, *, user_id, session_id, selected_files):
            calls.append((user_id, session_id))
            await sessions.insert_chat_message(session_id, user_id, "user", question)
            yield "Fixture answer."

        with (
            patch.dict(os.environ, {"NODE_ENV": "test", "ALLOW_MOCK_AUTH": "true"}),
            patch.multiple(sessions, SUPABASE_URL=None, SUPABASE_KEY=None, _local_sessions=[], _local_messages=[]),
            patch.object(server, "stream_question", stream),
            TestClient(server.app) as client,
        ):
            owner = {"Authorization": "Bearer mock_owner"}
            other = {"Authorization": "Bearer mock_other"}
            created = client.post("/chat/sessions", headers=owner, json={"title": "Owner session"})
            self.assertEqual(created.status_code, 200)
            session_id = created.json()["id"]
            messages_url = f"/chat/sessions/{session_id}/messages"
            session_url = f"/chat/sessions/{session_id}"
            self.assertEqual(client.patch(session_url, headers=other, json={"title": "Wrong owner"}).status_code, 404)
            self.assertEqual(client.patch(session_url, headers=owner, json={"title": "  "}).status_code, 422)
            renamed = client.patch(session_url, headers=owner, json={"title": "  Project notes  "})
            self.assertEqual(renamed.status_code, 200)
            self.assertEqual(client.get("/chat/sessions", headers=owner).json()[0]["title"], "Project notes")

            request = {"session_id": session_id, "question": "Fixture question"}
            self.assertEqual(client.get(messages_url, headers=other).status_code, 404)
            self.assertEqual(client.post("/chat", headers=other, json=request).status_code, 404)
            self.assertEqual(client.post("/chat", headers=owner, json={**request, "session_id": str(uuid4())}).status_code, 404)
            self.assertEqual(client.post("/chat", headers=owner, json={**request, "session_id": "invalid"}).status_code, 422)
            self.assertEqual(calls, [])

            answer = client.post("/chat", headers=owner, json=request)
            self.assertEqual(answer.status_code, 200)
            self.assertEqual(answer.text, "Fixture answer.")
            self.assertEqual(calls, [("owner", session_id)])
            self.assertEqual([row["content"] for row in client.get(messages_url, headers=owner).json()], ["Fixture question"])
            self.assertEqual(client.get(messages_url, headers=other).status_code, 404)

    def test_stream_acknowledges_success_and_reports_durable_save_failure(self):
        async def stream(question, **_kwargs):
            yield "Verified text."
            if question == "Failed save":
                raise sessions.ChatStorageUnavailable()

        with (
            patch.dict(os.environ, {"NODE_ENV": "production"}),
            patch.object(server, "chat_session_belongs_to", new_callable=AsyncMock, return_value=True),
            patch.object(server, "stream_question", stream),
            patch.dict(server.app.dependency_overrides, {server.get_current_user: lambda: "owner"}),
            TestClient(server.app) as client,
        ):
            for question, expected in (("Saved", "done"), ("Failed save", "error")):
                response = client.post(
                    "/chat",
                    headers={"Accept": "application/x-ndjson"},
                    json={"session_id": str(uuid4()), "question": question},
                )
                self.assertEqual(response.status_code, 200)
                first, last = map(json.loads, response.text.splitlines())
                self.assertEqual(first, {"type": "delta", "text": "Verified text."})
                self.assertEqual(last["type"], expected)

    def test_production_accepts_signed_jwt_and_rejects_mock_even_with_flag(self):
        signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        token = jwt.encode({"sub": "user_fixture", "aud": "docify-api"}, signer, algorithm="RS256")
        jwks = SimpleNamespace(get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=signer.public_key()))
        with (
            patch.dict(os.environ, {"NODE_ENV": "production", "ALLOW_MOCK_AUTH": "true", "CLERK_JWT_AUD": "docify-api"}),
            patch.multiple(auth, jwk_client=jwks, CLERK_JWKS_URL="https://clerk.invalid/jwks"),
            patch.object(server, "list_chat_sessions", new_callable=AsyncMock, return_value=[]),
            TestClient(server.app) as client,
        ):
            self.assertEqual(client.get("/chat/sessions", headers={"Authorization": "Bearer mock_user_fixture"}).status_code, 401)
            self.assertEqual(client.get("/chat/sessions", headers={"Authorization": f"Bearer {token}"}).status_code, 200)

    def test_session_verification_outage_fails_closed(self):
        session_id = str(uuid4())
        with (
            patch.dict(os.environ, {"NODE_ENV": "test", "ALLOW_MOCK_AUTH": "true"}),
            patch.object(server, "chat_session_belongs_to", side_effect=httpx.ConnectError("fixture outage")),
            patch.object(server, "stream_question", new_callable=AsyncMock) as stream,
            TestClient(server.app, headers={"Authorization": "Bearer mock_owner"}) as client,
        ):
            self.assertEqual(client.get(f"/chat/sessions/{session_id}/messages").status_code, 503)
            self.assertEqual(client.post("/chat", json={"session_id": session_id, "question": "Test"}).status_code, 503)
        stream.assert_not_called()

    def test_dotenv_key_fallback_preserves_production_auth_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory, ".env")
            env_file.write_text("GEMINI_API_KEY=fixture\nNODE_ENV=development\nALLOW_MOCK_AUTH=true\n", encoding="utf-8")
            with (
                patch.multiple(config_env, ENV_FILE=env_file, _loaded_mtime=None),
                patch.dict(os.environ, {"GEMINI_API_KEY": "", "NODE_ENV": "production", "ALLOW_MOCK_AUTH": "false"}),
            ):
                self.assertEqual(config_env.get_gemini_api_key(), "fixture")
                self.assertEqual(os.environ["NODE_ENV"], "production")
                self.assertEqual(os.environ["ALLOW_MOCK_AUTH"], "false")


class TestRemoteSessionOwnership(unittest.IsolatedAsyncioTestCase):
    async def test_remote_rename_filters_by_session_and_owner(self):
        session_id = str(uuid4())
        saved_row = {"id": session_id, "user_id": "owner", "title": "Updated chat"}

        def respond(request):
            self.assertEqual(request.method, "PATCH")
            self.assertEqual(request.url.path, "/rest/v1/chat_sessions")
            self.assertEqual(request.url.params["id"], f"eq.{session_id}")
            self.assertEqual(request.url.params["user_id"], "eq.owner")
            self.assertEqual(json.loads(request.content), {"title": "Updated chat"})
            return httpx.Response(200, json=[saved_row])

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with (
            patch.multiple(sessions, SUPABASE_URL="https://db.invalid", SUPABASE_KEY="fixture"),
            patch.object(sessions.httpx, "AsyncClient", return_value=client),
        ):
            self.assertEqual(await sessions.rename_chat_session(session_id, "owner", "Updated chat"), saved_row)

    async def test_remote_lookup_requires_session_and_owner(self):
        session_id = str(uuid4())

        def respond(request):
            self.assertEqual(request.url.path, "/rest/v1/chat_sessions")
            self.assertEqual(request.url.params["id"], f"eq.{session_id}")
            self.assertEqual(request.url.params["user_id"], "eq.other")
            return httpx.Response(200, json=[{"id": session_id, "user_id": "owner"}])

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with (
            patch.multiple(sessions, SUPABASE_URL="https://db.invalid", SUPABASE_KEY="fixture"),
            patch.object(sessions.httpx, "AsyncClient", return_value=client),
        ):
            self.assertFalse(await sessions.chat_session_belongs_to(session_id, "other"))
