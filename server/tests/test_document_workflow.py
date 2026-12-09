"""Opt-in HTTP workflow with real document parsing and Gemini calls."""

import os
import tempfile
import unittest
import pymupdf
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from app.agent import handlers, metadata_generator
from app.api import server, upload
from app.ingestion import cache
from app.memory import memory
from app.retrieval import bm25_index, parent_retrieval, retrieve
from app.vectorstore import store, supabase_client


@unittest.skipUnless(os.getenv("DOCIFY_LIVE_WORKFLOW_TESTS") == "1", "live document workflow is opt-in")
class TestDocumentWorkflow(unittest.TestCase):
    def test_upload_chat_replace_and_delete(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        data = root / "data"
        qdrant = QdrantClient(":memory:")
        self.addCleanup(qdrant.close)
        for module in (store, retrieve):
            self.enterContext(patch.object(module, "client", qdrant))
        for module in (upload, server, handlers, cache):
            self.enterContext(patch.object(module, "BASE_DIR", str(root)))
        self.enterContext(patch.multiple(upload, JOBS_DIR=str(data / "jobs"), job_store={}))
        self.enterContext(patch.object(cache, "CACHE_DIR", str(data / "cache")))
        self.enterContext(patch.multiple(handlers, PARSED_DIR=str(data / "parsed"), METADATA_DIR=str(data / "metadata")))
        self.enterContext(patch.multiple(bm25_index, BASE_DIR=str(root), _user_indexes={}))
        self.enterContext(patch.object(parent_retrieval, "PARSED_DIR", str(data / "parsed")))
        self.enterContext(patch.object(metadata_generator, "generate_and_save_metadata", new_callable=AsyncMock))
        self.enterContext(patch.object(memory, "_local_history", {}))
        self.enterContext(patch.multiple(supabase_client, SUPABASE_URL=None, SUPABASE_KEY=None, _local_documents=[]))
        self.enterContext(patch.dict(os.environ, {"ALLOW_MOCK_AUTH": "true", "NODE_ENV": "development"}))
        with TestClient(server.app, headers={"Authorization": "Bearer mock_workflow"}) as client:
            for extension in ("txt", "pdf"):
                with self.subTest(extension=extension):
                    self.exercise_document(client, extension)

    def exercise_document(self, client, extension):
        filename = f"Synthetic cancellation policy.{extension}"

        def submit(days):
            content = f"This synthetic policy lets a customer cancel their plan within {days} calendar days from purchase."
            media_type = "text/plain"
            data = content.encode()
            if extension == "pdf":
                media_type = "application/pdf"
                with pymupdf.open() as document:
                    page = document.new_page()
                    page.insert_textbox((48, 48, 520, 250), content)
                    data = document.tobytes()
            response = client.post("/upload", files={"file": (filename, data, media_type)})
            self.assertEqual(response.status_code, 202, response.text)
            status = client.get(f"/upload/status/{response.json()['job_id']}")
            self.assertEqual(status.json()["status"], "completed", status.text)
            return data, media_type

        def ask(files=None):
            response = client.post("/chat", json={"question": "What is the cancellation window in days?", "selected_files": files})
            self.assertEqual(response.status_code, 200, response.text)
            return response.text

        data, media_type = submit(37)
        self.assertIn(filename, client.get("/upload/files").json()["files"])
        renamed = client.post("/upload", files={"file": (f"renamed-{filename}", data, media_type)})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json()["filename"], filename)
        if extension == "pdf":
            preview = client.get("/files/preview", params={"filename": filename, "page": 1})
            self.assertEqual(preview.status_code, 200)
            self.assertTrue(preview.content.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertRegex(ask([filename]), r"\b37\b")
        submit(19)
        replacement = ask([filename])
        self.assertRegex(replacement, r"\b19\b")
        self.assertNotRegex(replacement, r"\b37\b")
        deleted = client.delete(f"/upload/files/{filename}")
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertNotIn(filename, client.get("/upload/files").json()["files"])
        self.assertIn("couldn't find evidence", ask())
