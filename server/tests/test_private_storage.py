import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.api import server, upload
from app.ingestion import private_storage as storage


class TestPrivateStorage(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.objects = {}
        self.unavailable = False
        self.enterContext(patch.dict("os.environ", {
            "SUPABASE_DOCUMENT_BUCKET": "fixture", "NODE_ENV": "test", "ALLOW_MOCK_AUTH": "true",
        }))
        self.enterContext(patch.object(storage, "_hydrated", set()))
        transport = httpx.MockTransport(self.storage_response)
        self.enterContext(patch.object(storage, "_client", side_effect=lambda: httpx.Client(
            transport=transport, base_url="https://fixture.invalid/storage/v1/",
        )))

    def storage_response(self, request):
        if self.unavailable:
            return httpx.Response(503)
        path = request.url.path.removeprefix("/storage/v1/")
        if path == "object/list/fixture":
            prefix = "object/fixture/" + json.loads(request.content)["prefix"]
            return httpx.Response(200, json=[
                {"name": key.removeprefix(prefix)} for key in self.objects if key.startswith(prefix)
            ])
        if request.method == "POST":
            self.objects[path] = request.read()
            return httpx.Response(200)
        if request.method == "DELETE":
            for key in json.loads(request.content)["prefixes"]:
                self.objects.pop("object/fixture/" + key, None)
            return httpx.Response(200, json=[])
        return httpx.Response(200, content=self.objects[path])

    def save(self, user, filename, text):
        paths = storage._paths(self.root / "old" / "data", user, filename)
        paths["original"].parent.mkdir(parents=True)
        paths["chunks.json"].parent.mkdir(parents=True)
        paths["renders"].mkdir(parents=True)
        render = paths["renders"] / "page_1.png"
        paths["original"].write_bytes(text.encode())
        paths["chunks.json"].write_text(json.dumps([{
            "id": "fixture", "source_file": filename, "text": text,
            "page": 1, "page_render": str(render),
        }]), encoding="utf-8")
        render.write_bytes(b"fixture preview")
        storage.publish(self.root / "old" / "data", user, filename)

    def test_two_tenants_restore_original_preview_and_parsed_page_on_cold_cache(self):
        self.save("one", "alpha.pdf", "alpha evidence")
        self.save("two", "beta.pdf", "beta evidence")
        base = self.root / "restarted"
        with (
            patch.object(server, "BASE_DIR", str(base)),
            patch.object(upload, "BASE_DIR", str(base)),
            TestClient(server.app) as client,
        ):
            for user, filename, other in (("one", "alpha.pdf", "beta.pdf"), ("two", "beta.pdf", "alpha.pdf")):
                headers = {"Authorization": f"Bearer mock_{user}"}
                self.assertEqual(client.get("/upload/files", headers=headers).json(), {"files": [filename]})
                self.assertEqual(client.get("/files/pdf", headers=headers, params={"filename": filename}).text,
                                 f"{filename[:-4]} evidence")
                preview = client.get("/files/preview", headers=headers, params={"filename": filename, "page": 1})
                self.assertEqual(preview.content, b"fixture preview")
                self.assertEqual(client.get("/files/pdf", headers=headers, params={"filename": other}).status_code, 404)
                paths = storage._paths(base / "data", user, filename)
                chunk = json.loads(paths["chunks.json"].read_text(encoding="utf-8"))[0]
                self.assertEqual(chunk["page"], 1)
                self.assertEqual(Path(chunk["page_render"]), paths["renders"] / "page_1.png")

    def test_remote_delete_is_reflected_after_restart(self):
        self.save("one", "alpha.pdf", "alpha evidence")
        storage.delete("one", "alpha.pdf")
        base = self.root / "restarted"
        storage.hydrate(base, "one")
        self.assertFalse(storage._paths(base, "one", "alpha.pdf")["original"].exists())

    def test_upload_reuses_restored_document_after_restart(self):
        self.save("one", "alpha.pdf", "alpha evidence")
        base = self.root / "restarted"
        with (
            patch.object(server, "BASE_DIR", str(base)),
            patch.object(upload, "BASE_DIR", str(base)),
            patch("app.vectorstore.store.has_vectors_for_file", return_value=True) as vectors,
            patch.object(upload, "process_pdf_pipeline") as pipeline,
            TestClient(server.app) as client,
        ):
            response = client.post("/upload", headers={"Authorization": "Bearer mock_one"},
                files={"file": ("copy.pdf", b"alpha evidence", "application/pdf")})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["filename"], "alpha.pdf")
            vectors.assert_called_once_with("one", "alpha.pdf", expected_ids=["fixture"])
            pipeline.assert_not_called()

    def test_provider_outage_fails_closed_and_can_retry(self):
        self.save("one", "alpha.pdf", "alpha evidence")
        self.unavailable = True
        base = str(self.root / "restarted")
        with (
            patch.object(server, "BASE_DIR", base),
            patch.object(upload, "BASE_DIR", base),
            TestClient(server.app) as client,
        ):
            headers = {"Authorization": "Bearer mock_one"}
            self.assertEqual(client.get("/upload/files", headers=headers).status_code, 503)
            self.unavailable = False
            self.assertEqual(client.get("/upload/files", headers=headers).json(), {"files": ["alpha.pdf"]})
