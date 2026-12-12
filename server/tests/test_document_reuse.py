import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient, models

from app.api import server, upload
from app.ingestion import cache
from app.vectorstore import store


class TestDocumentReuse(unittest.TestCase):
    def test_merkle_root_matches_across_inputs_and_preserves_leaf_order(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cache, "MERKLE_CHUNK_SIZE", 2):
            path = Path(tmp, "document.txt")
            path.write_bytes(b"AABBCC")
            fingerprint = cache.fingerprint_file(path)
            self.assertEqual(fingerprint, cache.fingerprint_bytes(b"AABBCC"))
            self.assertEqual(fingerprint[0], cache.compute_bytes_hash(b"AABBCC"))
            self.assertNotEqual(fingerprint[1], cache.fingerprint_bytes(b"BBAACC")[1])
            self.assertNotEqual(fingerprint[1], cache.fingerprint_bytes(b"AABBCCCC")[1])

    def test_upload_reuses_existing_filename_and_rejects_missing_revision_vectors(self):
        owner, other = "owner", "other"
        filename = "existing.txt"
        content = b"The original evidence."
        ids = [str(uuid4()), str(uuid4())]
        qdrant = QdrantClient(":memory:")
        self.addCleanup(qdrant.close)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "data" / "cleaned_pdfs" / owner / filename
            parsed = base / "data" / "parsed" / owner / ".by-filename" / (filename + ".json")
            for path in (source, parsed):
                path.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(content)
            parsed.write_text(json.dumps([{"id": id_, "source_file": filename} for id_ in ids]), encoding="utf-8")
            cache.remember_indexed_document(base / "data", owner, filename, source, parsed)
            qdrant.create_collection(store.COLLECTION_NAME, vectors_config=models.VectorParams(
                size=2, distance=models.Distance.COSINE,
            ))
            qdrant.upsert(store.COLLECTION_NAME, points=[
                models.PointStruct(id=id_, vector=[1.0, 0.0], payload={"user_id": owner, "source_file": filename})
                for id_ in ids
            ])
            with (
                patch.dict("os.environ", {"NODE_ENV": "test", "ALLOW_MOCK_AUTH": "true", "SUPABASE_DOCUMENT_BUCKET": ""}),
                patch.object(upload, "BASE_DIR", str(base)),
                patch.object(upload, "JOBS_DIR", str(base / "jobs")),
                patch.object(upload, "_pending_uploads", {}),
                patch.object(upload, "process_pdf_pipeline") as pipeline,
                patch.object(store, "client", qdrant),
                TestClient(server.app) as client,
            ):
                def upload_file(user, contents):
                    return client.post(
                        "/upload", headers={"Authorization": f"Bearer mock_{user}"},
                        files={"file": ("renamed.txt", contents, "text/plain")},
                    )

                reused = upload_file(owner, content)
                self.assertEqual(reused.status_code, 200)
                self.assertEqual(reused.json()["filename"], filename)
                pipeline.assert_not_called()

                for user, contents in ((owner, content + b" Changed."), (other, content)):
                    self.assertEqual(upload_file(user, contents).status_code, 202)

                # A partially indexed revision must be rebuilt.
                qdrant.delete(store.COLLECTION_NAME, points_selector=models.PointIdsList(points=[ids[1]]))
                self.assertEqual(upload_file(owner, content).status_code, 202)
                self.assertEqual(pipeline.call_count, 3)

    def test_duplicate_pending_upload_uses_same_job(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(upload, "_pending_uploads", {}),
            patch.object(upload, "job_store", {}),
            patch.object(upload, "process_pdf_pipeline"),
        ):
            with patch.object(upload, "BASE_DIR", tmp), patch.object(upload, "JOBS_DIR", str(Path(tmp, "jobs"))):
                first_tasks, second_tasks = BackgroundTasks(), BackgroundTasks()
                first = upload._accept_file_upload("first.txt", b"same", first_tasks, "owner")
                second = upload._accept_file_upload("second.txt", b"same", second_tasks, "owner")
                self.assertEqual(first.status_code, 202)
                self.assertEqual(json.loads(first.body)["job_id"], json.loads(second.body)["job_id"])
                self.assertEqual(len(first_tasks.tasks), 1)
                self.assertEqual(second_tasks.tasks, [])
