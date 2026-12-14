"""Opt-in, content-free tracing through a private OpenTelemetry provider."""

import logging
import os
from base64 import b64encode
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

from app.logging_utils import get_logger, log_event

logger = get_logger("docify.tracing")
_tracer = ContextVar("docify_tracer", default=None)
_HOSTS = {"eu": "https://cloud.langfuse.com", "us": "https://us.cloud.langfuse.com"}
_ROUTES = {"/chat": "chat", "/upload": "upload", "/upload/youtube": "upload.youtube"}


@lru_cache(maxsize=1)
def get_tracer():
    if os.getenv("DOCIFY_LANGFUSE_ENABLED", "").strip().lower() != "true":
        return None

    public = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    secret = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    host = _HOSTS.get(os.getenv("DOCIFY_LANGFUSE_REGION", "eu").strip().lower())
    try:
        ratio = float(os.getenv("DOCIFY_TRACE_SAMPLE_RATE", "0.05"))
        if not public or not secret or not host or not 0 <= ratio <= 1:
            raise ValueError
    except ValueError:
        log_event(logger, "tracing.invalid_configuration", level=logging.WARNING)
        return None
    if ratio == 0:
        return None

    try:
        credentials = b64encode(f"{public}:{secret}".encode()).decode()
        exporter = OTLPSpanExporter(
            endpoint=f"{host}/api/public/otel/v1/traces",
            headers={
                "Authorization": f"Basic {credentials}",
                "x-langfuse-ingestion-version": "4",
            },
            timeout=2,
        )
        # Construct the resource explicitly so OTEL_RESOURCE_ATTRIBUTES cannot
        # introduce host, tenant, or other environment-specific attributes.
        provider = TracerProvider(
            sampler=ParentBased(TraceIdRatioBased(ratio)),
            resource=Resource({"service.name": "docify"}),
        )
        provider.add_span_processor(BatchSpanProcessor(
            exporter, max_queue_size=128, max_export_batch_size=32, schedule_delay_millis=1000,
        ))
        return provider.get_tracer("docify")
    except Exception as error:
        log_event(logger, "tracing.initialization_failed", level=logging.WARNING,
                  error_type=type(error).__name__)
        return None


@contextmanager
def request_span(method, path, correlation_id):
    """Start traces only for the fixed chat and upload entry points."""
    operation = _ROUTES.get(path) if method == "POST" else None
    tracer = get_tracer() if operation else None
    if tracer is None:
        yield None
        return

    with tracer.start_as_current_span(
        operation, context=Context(),
        attributes={"http.request.method": "POST", "http.route": path, "docify.request_id": correlation_id},
        kind=trace.SpanKind.SERVER, record_exception=False, set_status_on_exception=False,
    ) as span:
        token = _tracer.set(tracer if span.is_recording() else None)
        try:
            yield span
        except Exception:
            span.set_status(trace.StatusCode.ERROR)
            raise
        finally:
            _tracer.reset(token)


@contextmanager
def trace_stage(name):
    """Measure an internal stage using a fixed name and no application data."""
    tracer = _tracer.get()
    if tracer is None:
        yield
        return
    with tracer.start_as_current_span(
        name, record_exception=False, set_status_on_exception=False,
    ) as span:
        try:
            yield
        except Exception:
            span.set_status(trace.StatusCode.ERROR)
            raise


def mark_trace_error():
    if _tracer.get() is not None:
        trace.get_current_span().set_status(trace.StatusCode.ERROR)
