import unittest
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException

from app.api import upload


class TestYouTubeImport(unittest.IsolatedAsyncioTestCase):
    async def test_blocked_import_stops_after_one_request_and_offers_transcript(self):
        tasks = BackgroundTasks()
        with patch.object(upload.yt_dlp, "YoutubeDL") as client:
            extract = client.return_value.__enter__.return_value.extract_info
            extract.side_effect = RuntimeError("Sign in to confirm you’re not a bot")
            response = await upload.upload_youtube_url("https://youtu.be/CLn76c8ESq4", tasks, "owner")
            self.assertEqual(response.status_code, 202)
            extract.assert_not_called()
            await tasks()
            extract.assert_called_once()
            job_id = tasks.tasks[0].args[2]
            self.assertEqual(upload._get_job(job_id).error, upload.YOUTUBE_ACCESS_ERROR)

    async def test_manual_transcript_preserves_timestamps_and_uses_existing_indexer(self):
        tasks = BackgroundTasks()
        with (
            patch.object(upload.yt_dlp, "YoutubeDL") as client,
            patch.object(upload, "_save_source") as save,
            patch.object(upload, "process_pdf_pipeline") as index,
        ):
            response = await upload.upload_youtube_url(
                "https://youtu.be/CLn76c8ESq4?si=shared",
                tasks,
                "owner",
                transcript="0:12\r\nFirst line\r\n1:01:24\r\nSecond line",
            )
            self.assertEqual(response.status_code, 202)
            await tasks()
            client.assert_not_called()
            name, content, user, job_id = save.call_args.args
            self.assertEqual(user, "owner")
            self.assertIn(b"https://www.youtube.com/watch?v=CLn76c8ESq4", content)
            self.assertIn(b"[0:12]", content)
            self.assertIn(b"[1:01:24]", content)
            index.assert_called_once_with(name, job_id, user, pdf_hash=upload.compute_bytes_hash(content))

    async def test_non_youtube_host_is_rejected(self):
        with self.assertRaises(HTTPException) as raised:
            await upload.upload_youtube_url("https://example.com/?list=abc", BackgroundTasks(), "owner")
        self.assertEqual(raised.exception.status_code, 400)
