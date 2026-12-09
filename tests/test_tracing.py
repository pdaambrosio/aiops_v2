import pytest

from agents.graph import AgentGraph
from tests.fakes import make_fake_llm
from utils import Observation, Tracing, in_memory_tracing, tracing

DF_CHEIO = {
    "success": True,
    "returncode": 0,
    "stderr": "",
    "error": None,
    "stdout": "Filesystem Size Used Avail Use% Mounted on\n/dev/sda1 50G 48G 2G 96% /",
}


@pytest.fixture
def traced():
    tracer, exporter = in_memory_tracing()
    yield tracer, exporter
    tracer.close()


@pytest.fixture
def tracer(traced):
    return traced[0]


@pytest.fixture
def exporter(traced):
    return traced[1]


@pytest.fixture
def build_graph(monkeypatch, tracer):
    monkeypatch.setattr("agents.graph.execute", lambda command, timeout=None: dict(DF_CHEIO))
    monkeypatch.setattr("agents.graph.search_playbook", lambda query: "# Disco cheio\nSintoma: ...")

    def _build(calls=(("espaco_disco", None),)):
        fake_llm = make_fake_llm(calls)
        monkeypatch.setattr("agents.graph.get_llm", lambda *a, **k: fake_llm)
        return AgentGraph(tracing=tracer, confirm_callback=lambda payload: "s")

    return _build


def spans_by_name(exporter, tracer):
    tracer.flush()
    return {span.name: span for span in exporter.get_finished_spans()}


def parent_id(span):
    assert span.parent is not None
    return span.parent.span_id


def test_disabled_tracing_records_nothing():
    disabled = Tracing()

    assert disabled.enabled is False
    with disabled.observation(name="qualquer") as span:
        assert isinstance(span, Observation)
        assert span.span is None
        span.update(output="ignorado", error="ignorado")
    disabled.flush()
    disabled.close()


def test_tracing_is_off_unless_enabled(monkeypatch):
    monkeypatch.setattr(tracing, "TRACING_ENABLED", False)
    tracing.get_tracing.cache_clear()

    result = tracing.get_tracing()

    tracing.get_tracing.cache_clear()
    assert result.enabled is False


def test_enabled_tracing_exports_to_the_phoenix_project(monkeypatch):
    monkeypatch.setattr(tracing, "TRACING_ENABLED", True)
    monkeypatch.setattr(tracing, "PHOENIX_COLLECTOR_ENDPOINT", "http://127.0.0.1:9/")
    monkeypatch.setattr(tracing, "PHOENIX_PROJECT_NAME", "projeto-teste")
    tracing.get_tracing.cache_clear()

    result = tracing.get_tracing()

    tracing.get_tracing.cache_clear()
    assert result.enabled is True
    assert result.provider is not None
    assert result.provider.resource.attributes["openinference.project.name"] == "projeto-teste"
    result.close()


def test_tool_span_records_input_output_and_failure(traced):
    tracer, exporter = traced
    with tracer.observation(name="tool:x", as_type="tool", input="df -h") as span:
        span.update(output={"a": 1}, metadata={"success": False}, error="comando falhou")

    (finished,) = exporter.get_finished_spans()
    attributes = finished.attributes or {}
    assert attributes["openinference.span.kind"] == "TOOL"
    assert attributes["input.value"] == "df -h"
    assert attributes["output.value"] == '{"a": 1}'
    assert attributes["output.mime_type"] == "application/json"
    assert finished.status.description == "comando falhou"


def test_one_question_creates_a_trace_with_nodes_tools_and_rag(build_graph, exporter, tracer):
    graph = build_graph()
    graph.diagnose("o disco está cheio?")
    spans = spans_by_name(exporter, tracer)

    session_ids = {(span.attributes or {}).get("session.id") for span in spans.values()}
    assert session_ids - {None} == {graph.session_id}
    expected = {"diagnose", "decide_tool", "execute", "tool:espaco_disco", "finalize"}
    assert expected | {"rag:search_playbook"} <= set(spans)
    assert len({span.context.trace_id for span in spans.values()}) == 1
    span_ids = {span.context.span_id for span in spans.values()}
    root = spans["diagnose"]
    assert root.parent is None or root.parent.span_id not in span_ids


def test_parallel_commands_stay_inside_the_execute_node(build_graph, exporter, tracer):
    graph = build_graph(calls=(("espaco_disco", None), ("memoria_livre", None)))
    graph.diagnose("como estão disco e memória?")
    spans = spans_by_name(exporter, tracer)

    execute_id = spans["execute"].context.span_id
    assert parent_id(spans["tool:espaco_disco"]) == execute_id
    assert parent_id(spans["tool:memoria_livre"]) == execute_id


def test_confirmation_pause_continues_in_the_same_trace(build_graph, exporter, tracer):
    build_graph(calls=(("ping", {"host": "8.8.8.8"}),)).diagnose("o ip 8.8.8.8 responde?")
    tracer.flush()
    spans = exporter.get_finished_spans()

    assert len({span.context.trace_id for span in spans}) == 1
    assert [span.name for span in spans].count("diagnose") == 2
    assert "tool:ping" in {span.name for span in spans}
