import hashlib
import json
import secrets
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Literal, cast

from openinference.instrumentation import using_attributes
from openinference.instrumentation.langchain import LangChainInstrumentor, get_current_span
from openinference.semconv.trace import OpenInferenceSpanKindValues, SpanAttributes
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import NonRecordingSpan, Span, SpanContext, Status, StatusCode, TraceFlags
from phoenix.otel import register

from config import (
    PHOENIX_API_KEY,
    PHOENIX_COLLECTOR_ENDPOINT,
    PHOENIX_PROJECT_NAME,
    TRACING_ENABLED,
)
from utils.logger import get_logger

logger = get_logger(__name__)

ObservationType = Literal["span", "tool", "retriever"]

_SPAN_KINDS = {
    "agent": OpenInferenceSpanKindValues.AGENT,
    "span": OpenInferenceSpanKindValues.CHAIN,
    "tool": OpenInferenceSpanKindValues.TOOL,
    "retriever": OpenInferenceSpanKindValues.RETRIEVER,
}


def _as_text(value: Any) -> tuple[str, str]:
    if isinstance(value, str):
        return value, "text/plain"
    return json.dumps(value, ensure_ascii=False, default=str), "application/json"


class Observation:
    def __init__(self, span: Span | None = None) -> None:
        self.span = span

    def update(
        self,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        if self.span is None:
            return
        if output is not None:
            text, mime_type = _as_text(output)
            self.span.set_attribute(SpanAttributes.OUTPUT_VALUE, text)
            self.span.set_attribute(SpanAttributes.OUTPUT_MIME_TYPE, mime_type)
        if metadata is not None:
            self.span.set_attribute(SpanAttributes.METADATA, _as_text(metadata)[0])
        if error is not None:
            self.span.set_status(Status(StatusCode.ERROR, error))


def _instrumentor() -> LangChainInstrumentor:
    factory = cast(Callable[[], LangChainInstrumentor], LangChainInstrumentor)
    return factory()


def _trace_context(seed: str) -> Context:
    trace_id = int.from_bytes(hashlib.sha256(seed.encode()).digest()[:16])
    parent = SpanContext(
        trace_id=trace_id,
        span_id=secrets.randbits(64),
        is_remote=True,
        trace_flags=TraceFlags(TraceFlags.SAMPLED),
    )
    return trace.set_span_in_context(NonRecordingSpan(parent))


class Tracing:
    def __init__(self, provider: TracerProvider | None = None) -> None:
        self.provider = provider
        self.tracer = provider.get_tracer(__name__) if provider else None
        if provider is not None:
            instrumentor = _instrumentor()
            if instrumentor.is_instrumented_by_opentelemetry:
                instrumentor.uninstrument()
            instrumentor.instrument(tracer_provider=provider)

    @property
    def enabled(self) -> bool:
        return self.tracer is not None

    def _start(
        self,
        name: str,
        kind: str,
        input: Any,
        context: Context | None,
        extra: dict[str, str | list[str]] | None = None,
    ) -> Iterator[Observation]:
        assert self.tracer is not None
        attributes: dict[str, str | list[str]] = {
            SpanAttributes.OPENINFERENCE_SPAN_KIND: _SPAN_KINDS[kind].value,
            **(extra or {}),
        }
        if input is not None:
            text, mime_type = _as_text(input)
            attributes[SpanAttributes.INPUT_VALUE] = text
            attributes[SpanAttributes.INPUT_MIME_TYPE] = mime_type
        with self.tracer.start_as_current_span(
            name, context=context, attributes=attributes
        ) as span:
            yield Observation(span)

    @contextmanager
    def trace(
        self, name: str, input: Any, session_id: str, tags: list[str], seed: str | None = None
    ) -> Iterator[Observation]:
        if self.tracer is None:
            yield Observation()
            return

        context = _trace_context(seed) if seed else None
        with using_attributes(session_id=session_id, tags=tags):
            extra: dict[str, str | list[str]] = {
                SpanAttributes.SESSION_ID: session_id,
                SpanAttributes.TAG_TAGS: tags,
            }
            yield from self._start(name, "agent", input, context, extra)

    @contextmanager
    def observation(
        self, name: str, as_type: ObservationType = "span", input: Any = None
    ) -> Iterator[Observation]:
        if self.tracer is None:
            yield Observation()
            return

        node = get_current_span()
        context = trace.set_span_in_context(node) if node is not None else None
        yield from self._start(name, as_type, input, context)

    def flush(self) -> None:
        if self.provider is not None:
            self.provider.force_flush()

    def close(self) -> None:
        if self.provider is None:
            return
        self.provider.force_flush()
        _instrumentor().uninstrument()
        self.provider.shutdown()


def in_memory_tracing() -> tuple[Tracing, InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return Tracing(provider), exporter


@lru_cache(maxsize=1)
def get_tracing() -> Tracing:
    if not TRACING_ENABLED:
        return Tracing()

    provider = register(
        endpoint=f"{PHOENIX_COLLECTOR_ENDPOINT.rstrip('/')}/v1/traces",
        project_name=PHOENIX_PROJECT_NAME,
        api_key=PHOENIX_API_KEY,
        protocol="http/protobuf",
        batch=True,
        set_global_tracer_provider=False,
        verbose=False,
    )
    logger.info(f"tracing: enviando traces para {PHOENIX_COLLECTOR_ENDPOINT}")
    return Tracing(provider)
