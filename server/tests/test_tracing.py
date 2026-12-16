import tempfile
import threading
import unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace

from fastapi.testclient import TestClient
from opentelemetry.sdk.resources import Resource
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_OFF, ALWAYS_ON
from opentelemetry.trace import StatusCode

from app import tracing
from app.api import server, upload
from app.llm import gemini


class TestTracing(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {
            "NODE_ENV": "test", "ALLOW_MOCK_AUTH": "true", "SUPABASE_DOCUMENT_BUCKET": "",
            "DOCIFY_LANGFUSE_CAPTURE_PROMPTS": "false", "DOCIFY_LANGFUSE_ENVIRONMENT": "",
        }))

    def tracer(self, exporter, sampling=ALWAYS_ON, *, batched=False):
        provider = TracerProvider(
            sampler=sampling, resource=Resource({"service.name": "docify"}), shutdown_on_exit=False,
        )
        processor = BatchSpanProcessor(exporter, schedule_delay_millis=1) if batched else SimpleSpanProcessor(exporter)
        provider.add_span_processor(processor)
        self.addCleanup(provider.shutdown)
        self.enterContext(patch.object(tracing, "get_tracer", return_value=provider.get_tracer("docify")))
        return provider

    def test_opt_in_only_and_cloud_otlp_authentication(self):
        config = {
            "DOCIFY_LANGFUSE_ENABLED": "false", "DOCIFY_LANGFUSE_REGION": "us",
            "DOCIFY_TRACE_SAMPLE_RATE": "0.05", "LANGFUSE_PUBLIC_KEY": "pk", "LANGFUSE_SECRET_KEY": "sk",
        }
        with patch.dict("os.environ", config) as env, patch.object(tracing, "OTLPSpanExporter") as exporter:
            try:
                tracing.get_tracer.cache_clear()
                self.assertIsNone(tracing.get_tracer())
                exporter.assert_not_called()
                env["DOCIFY_LANGFUSE_ENABLED"] = "true"
                env["DOCIFY_TRACE_SAMPLE_RATE"] = "0"
                tracing.get_tracer.cache_clear()
                self.assertIsNone(tracing.get_tracer())
                exporter.assert_not_called()
                env["DOCIFY_TRACE_SAMPLE_RATE"] = "0.05"
                tracing.get_tracer.cache_clear()
                with patch.object(tracing, "TracerProvider") as provider:
                    self.assertIsNotNone(tracing.get_tracer())
                    self.assertIn("0.05", provider.call_args.kwargs["sampler"].get_description())
                exporter.assert_called_once_with(
                    endpoint="https://us.cloud.langfuse.com/api/public/otel/v1/traces",
                    headers={"Authorization": "Basic cGs6c2s=", "x-langfuse-ingestion-version": "4"},
                    timeout=2,
                )
            finally:
                tracing.get_tracer.cache_clear()

    def test_chat_spans_keep_only_allowed_metadata_and_error_has_no_exception_text(self):
        exporter = InMemorySpanExporter()
        self.tracer(exporter)

        async def stream(*_args, **_kwargs):
            try:
                with tracing.trace_stage("chat.verify_claims"):
                    raise RuntimeError("private evidence in exception")
            except RuntimeError:
                yield "private answer fixture"

        with patch.object(server, "stream_question", stream), TestClient(server.app) as client:
            response = client.post(
                "/chat?token=private-query", json={"question": "private question fixture"},
                headers={"Authorization": "Bearer mock_private_account", "Accept": "application/x-ndjson"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertIn("private answer fixture", response.text)
            client.get("/health")
        child, root = exporter.get_finished_spans()
        self.assertEqual(root.name, "chat")
        self.assertEqual(child.parent.span_id, root.context.span_id)
        self.assertEqual(child.status.status_code, StatusCode.ERROR)
        self.assertIsNone(child.status.description)
        self.assertEqual(list(child.events), [])
        self.assertEqual(dict(child.attributes), {})
        self.assertEqual(dict(root.attributes), {
            "docify.request_id": response.headers["x-request-id"], "http.route": "/chat",
            "http.request.method": "POST", "http.response.status_code": 200, "docify.response_completed": True,
        })
        self.assertEqual(dict(root.resource.attributes), {"service.name": "docify"})

    def test_unsampled_request_exports_no_root_or_child(self):
        exporter = InMemorySpanExporter()
        self.tracer(exporter, sampling=ALWAYS_OFF)
        with tracing.request_span("POST", "/chat", "fixture"):
            with tracing.trace_stage("chat.retrieve"):
                pass
        self.assertEqual(exporter.get_finished_spans(), ())

    def test_prompt_capture_is_opt_in_and_masks_common_credentials(self):
        exporter = InMemorySpanExporter()
        self.tracer(exporter)
        question = "Explain warranty for test@example.com token=private-token"
        payload = SimpleNamespace(
            prompt_feedback=None, candidates=[], text="private answer",
            usage_metadata=SimpleNamespace(prompt_token_count=20, candidates_token_count=7, thoughts_token_count=3),
        )
        models = SimpleNamespace(generate_content=AsyncMock(return_value=payload))

        async def fixture_stream(*_args, **_kwargs):
            yield await gemini.generate_answer_async("private assembled prompt")

        with (
            patch.dict("os.environ", {"DOCIFY_LANGFUSE_CAPTURE_PROMPTS": "true", "DOCIFY_LANGFUSE_ENVIRONMENT": "staging"}),
            patch.object(server, "stream_question", fixture_stream),
            patch.object(gemini, "get_genai_client", return_value=SimpleNamespace(aio=SimpleNamespace(models=models))),
            TestClient(server.app) as client,
        ):
            response = client.post("/chat", json={"question": question}, headers={"Authorization": "Bearer mock_owner"})
            self.assertEqual(response.status_code, 200)
        generation, root = exporter.get_finished_spans()
        self.assertEqual(root.attributes["langfuse.environment"], "staging")
        self.assertEqual(root.attributes["langfuse.observation.input"], '{"question": "Explain warranty for [redacted] [redacted]"}')
        self.assertEqual(generation.attributes["langfuse.observation.type"], "generation")
        self.assertEqual(generation.attributes["langfuse.observation.model.name"], gemini.GEMINI_MODEL)
        self.assertEqual(generation.attributes["langfuse.observation.usage_details"], '{"input": 20, "output": 10}')
        self.assertNotIn("private", str(dict(generation.attributes)))

    def test_real_http_export_serializes_only_explicit_span_data(self):
        requests = []

        class Collector(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append((self.path, self.headers.get("Authorization"),
                                 self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *_args):
                pass

        with HTTPServer(("127.0.0.1", 0), Collector) as listener:
            thread = threading.Thread(target=listener.serve_forever, daemon=True)
            thread.start()
            try:
                self.tracer(tracing.OTLPSpanExporter(
                    endpoint=f"http://127.0.0.1:{listener.server_port}/api/public/otel/v1/traces",
                    headers={"Authorization": "Basic fixture", "x-langfuse-ingestion-version": "4"},
                    timeout=2,
                ))
                with tracing.request_span("POST", "/chat", "fixture-request"):
                    with tracing.trace_stage("chat.retrieve"):
                        provisional_document = "sensitive fixture"
                        self.assertTrue(provisional_document)
                path, authorization, payload = requests[-1]
                self.assertEqual(path, "/api/public/otel/v1/traces")
                self.assertEqual(authorization, "Basic fixture")
                self.assertNotIn(b"sensitive fixture", payload)
                self.assertNotIn(b"Basic fixture", payload)
                proto = ExportTraceServiceRequest.FromString(payload)
                root = proto.resource_spans[0].scope_spans[0].spans[0]
                self.assertEqual(root.name, "chat")
                self.assertIn("docify.request_id", {entry.key for entry in root.attributes})
            finally:
                listener.shutdown()
                thread.join()

    def test_exporter_outage_does_not_break_chat_or_background_upload(self):
        failed = threading.Event()
        emitted = []

        class BrokenExporter(SpanExporter):
            def export(self, spans):
                emitted.extend(spans)
                failed.set()
                raise RuntimeError("fixture collector unavailable")

        provider = self.tracer(BrokenExporter(), batched=True)

        async def stream(*_args, **_kwargs):
            yield "fixture answer"

        def index(*_args):
            with tracing.trace_stage("upload.index"):
                pass

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(upload, "BASE_DIR", directory),
            patch.object(upload, "JOBS_DIR", str(Path(directory, "jobs"))),
            patch.object(upload, "job_store", {}),
            patch.object(upload, "process_pdf_pipeline", index),
            patch.object(server, "stream_question", stream),
            TestClient(server.app) as client,
        ):
            headers = {"Authorization": "Bearer mock_owner"}
            chat = client.post("/chat", headers=headers, json={"question": "fixture"})
            accepted = client.post("/upload", headers=headers, files={"file": ("secret.txt", b"text")})
            self.assertEqual(chat.text, "fixture answer")
            self.assertEqual(accepted.status_code, 202)
            self.assertTrue(failed.wait(3))
            provider.force_flush(timeout_millis=3000)
        spans = {span.name: span for span in emitted}
        self.assertEqual(spans["upload.index"].parent.span_id, spans["upload"].context.span_id)
        self.assertEqual(spans["upload"].attributes["docify.request_id"], accepted.headers["x-request-id"])
