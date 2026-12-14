import io
import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import server, upload
from app.api.cors import STAGING_API_HOST, STAGING_WEB_ORIGIN, configure_cors
from app.api.request_logging import RequestLoggingMiddleware
from app.logging_utils import JsonLogFormatter, get_logger, log_event, request_id


class TestRequestLogging(unittest.TestCase):
    def setUp(self):
        self.buffer = io.StringIO()
        handler = logging.StreamHandler(self.buffer)
        handler.setFormatter(JsonLogFormatter())
        root = get_logger()
        root.addHandler(handler)
        self.addCleanup(root.removeHandler, handler)
        self.enterContext(patch.dict("os.environ", {
            "NODE_ENV": "test", "ALLOW_MOCK_AUTH": "true", "SUPABASE_DOCUMENT_BUCKET": "",
        }))

    def events(self):
        return [json.loads(line) for line in self.buffer.getvalue().splitlines()]

    def test_browser_can_read_request_id_and_preflight_has_its_own_id(self):
        app = FastAPI()
        app.add_api_route("/health", lambda: {"status": "ok"})
        configure_cors(app, {"RENDER_EXTERNAL_HOSTNAME": STAGING_API_HOST})
        app.add_middleware(RequestLoggingMiddleware)
        with TestClient(app) as client:
            headers = {"Origin": STAGING_WEB_ORIGIN}
            preflight = client.options("/health", headers={
                **headers, "Access-Control-Request-Method": "GET",
            })
            response = client.get("/health", headers=headers)
        self.assertEqual(preflight.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], STAGING_WEB_ORIGIN)
        self.assertIn("x-request-id", response.headers["access-control-expose-headers"].lower())
        self.assertNotEqual(preflight.headers["x-request-id"], response.headers["x-request-id"])

    def test_returns_unique_server_ids_and_logs_route_template_without_input(self):
        with TestClient(server.app) as client:
            first = client.get("/upload/status/private-job?token=private-query",
                               headers={"Authorization": "Bearer mock_private_account", "X-Request-ID": "untrusted"})
            second = client.get("/health")
        self.assertEqual(first.status_code, 404)
        self.assertRegex(first.headers["x-request-id"], r"^[0-9a-f]{32}$")
        self.assertNotEqual(first.headers["x-request-id"], second.headers["x-request-id"])
        event = next(row for row in self.events() if row["request_id"] == first.headers["x-request-id"])
        self.assertEqual(event["route"], "/upload/status/{job_id}")
        self.assertEqual(event["method"], "GET")
        self.assertEqual(event["status_code"], 404)
        self.assertGreaterEqual(event["duration_ms"], 0)
        for value in ("private-job", "private-query", "private_account", "untrusted"):
            self.assertNotIn(value, self.buffer.getvalue())
        self.assertIsNone(request_id.get())

    def test_stream_keeps_request_id_until_the_last_response_chunk(self):
        async def stream(*_args, **_kwargs):
            log_event(get_logger("docify.chat"), "fixture.stream")
            yield "private answer fixture"

        with patch.object(server, "stream_question", stream), TestClient(server.app) as client:
            response = client.post("/chat", json={"question": "private question fixture"},
                                   headers={"Authorization": "Bearer mock_owner", "Accept": "application/x-ndjson"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("private answer fixture", response.text)
        rows = [row for row in self.events() if row["request_id"] == response.headers["x-request-id"]]
        self.assertEqual([row["event"] for row in rows],
                         ["chat.accepted", "fixture.stream", "http.request.complete"])
        self.assertNotIn("private question fixture", self.buffer.getvalue())
        self.assertNotIn("private answer fixture", self.buffer.getvalue())

    def test_background_upload_shares_the_request_id_and_job_id(self):
        def pipeline(_filename, job_id, _user, _hash):
            log_event(get_logger("docify.upload"), "fixture.background", job_id=job_id)

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(upload, "BASE_DIR", directory),
            patch.object(upload, "JOBS_DIR", str(Path(directory, "jobs"))),
            patch.object(upload, "job_store", {}),
            patch.object(upload, "process_pdf_pipeline", pipeline),
            TestClient(server.app) as client,
        ):
            response = client.post("/upload", files={"file": ("private.txt", b"fixture", "text/plain")},
                                   headers={"Authorization": "Bearer mock_owner"})
        self.assertEqual(response.status_code, 202)
        rows = {row["event"]: row for row in self.events() if "request_id" in row}
        for event in ("upload.queued", "fixture.background"):
            self.assertEqual(rows[event]["request_id"], response.headers["x-request-id"])
            self.assertEqual(rows[event]["job_id"], response.json()["job_id"])
        self.assertNotIn("private.txt", self.buffer.getvalue())

    def test_uncaught_error_returns_request_id_and_omits_exception_message(self):
        with (
            patch.object(server, "list_chat_sessions", side_effect=RuntimeError("private exception fixture")),
            TestClient(server.app, raise_server_exceptions=False) as client,
        ):
            response = client.get("/chat/sessions", headers={"Authorization": "Bearer mock_owner"})
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("private exception fixture", response.text)
        event = next(row for row in self.events() if row["event"] == "http.request.failed")
        self.assertEqual(event["request_id"], response.headers["x-request-id"])
        self.assertEqual(event["error_type"], "RuntimeError")
        self.assertNotIn("private exception fixture", self.buffer.getvalue())
