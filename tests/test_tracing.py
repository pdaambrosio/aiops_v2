from uuid import uuid4

import pytest
from langfuse import Langfuse
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agents.graph import AgentGraph
from tests.fakes import make_fake_llm
from utils import NoOpObservation, Tracing, tracing

DF_CHEIO = {
    "success": True,
    "returncode": 0,
    "stderr": "",
    "error": None,
    "stdout": "Filesystem Size Used Avail Use% Mounted on\n/dev/sda1 50G 48G 2G 96% /",
}


@pytest.fixture
def exporter():
    return InMemorySpanExporter()


@pytest.fixture
def in_memory_tracing(exporter):
    public_key = f"pk-teste-{uuid4()}"
    client = Langfuse(
        public_key=public_key,
        secret_key="sk-teste",
        base_url="http://127.0.0.1:9",
        span_exporter=exporter,
        tracer_provider=TracerProvider(),
    )
    return Tracing(client, public_key)


@pytest.fixture
def build_graph(monkeypatch, in_memory_tracing):
    monkeypatch.setattr("agents.graph.execute", lambda command, timeout=None: dict(DF_CHEIO))
    monkeypatch.setattr("agents.graph.search_playbook", lambda query: "# Disco cheio\nSintoma: ...")

    def _build(calls=(("espaco_disco", None),)):
        fake_llm = make_fake_llm(calls)
        monkeypatch.setattr("agents.graph.get_llm", lambda *a, **k: fake_llm)
        return AgentGraph(tracing=in_memory_tracing, confirm_callback=lambda payload: "s")

    return _build


def spans_by_name(exporter, in_memory_tracing):
    in_memory_tracing.flush()
    return {span.name: span for span in exporter.get_finished_spans()}


def parent_id(span):
    assert span.parent is not None
    return span.parent.span_id


def test_disabled_tracing_records_nothing():
    disabled = Tracing()

    assert disabled.enabled is False
    assert disabled.callbacks() == []
    with disabled.observation(name="qualquer") as span:
        assert isinstance(span, NoOpObservation)
        span.update(output="ignorado")


def test_without_keys_tracing_stays_off_with_warning(monkeypatch, caplog):
    monkeypatch.setattr(tracing, "TRACING_ENABLED", True)
    monkeypatch.setattr(tracing, "LANGFUSE_PUBLIC_KEY", None)
    monkeypatch.setattr(tracing, "LANGFUSE_SECRET_KEY", None)
    tracing.get_tracing.cache_clear()

    with caplog.at_level("WARNING"):
        result = tracing.get_tracing()

    tracing.get_tracing.cache_clear()
    assert result.enabled is False
    assert "LANGFUSE_PUBLIC_KEY" in caplog.text


def test_one_question_creates_a_trace_with_nodes_tools_and_rag(
    build_graph, exporter, in_memory_tracing
):
    build_graph().diagnose("o disco está cheio?")
    spans = spans_by_name(exporter, in_memory_tracing)

    expected = {"diagnose", "decide_tool", "execute", "tool:espaco_disco", "finalize"}
    assert expected | {"rag:search_playbook"} <= set(spans)
    assert len({span.context.trace_id for span in spans.values()}) == 1
    span_ids = {span.context.span_id for span in spans.values()}
    root = spans["diagnose"]
    assert root.parent is None or root.parent.span_id not in span_ids


def test_parallel_commands_stay_inside_the_execute_node(build_graph, exporter, in_memory_tracing):
    graph = build_graph(calls=(("espaco_disco", None), ("memoria_livre", None)))
    graph.diagnose("como estão disco e memória?")
    spans = spans_by_name(exporter, in_memory_tracing)

    execute_id = spans["execute"].context.span_id
    assert parent_id(spans["tool:espaco_disco"]) == execute_id
    assert parent_id(spans["tool:memoria_livre"]) == execute_id


def test_confirmation_pause_continues_in_the_same_trace(build_graph, exporter, in_memory_tracing):
    build_graph(calls=(("ping", {"host": "8.8.8.8"}),)).diagnose("o ip 8.8.8.8 responde?")
    in_memory_tracing.flush()
    spans = exporter.get_finished_spans()

    assert len({span.context.trace_id for span in spans}) == 1
    assert [span.name for span in spans].count("diagnose") == 2
    assert "tool:ping" in {span.name for span in spans}
