"""
Testes para agents/graph.py -- foco na memória de conversa da Fase 4.

O LLM é mockado (nada de Ollama) e `execute` é mockado (nada de subprocess),
então a suíte não depende do modelo local nem do sistema operacional. O que
se valida aqui é o contrato de memória entre perguntas: o resumo condensado
por pergunta (`AgentGraph.conversation`) chega ao prompt da pergunta
seguinte, o `executed`/`history` são resetados a cada pergunta (não vazam
entre perguntas), e a janela de conversa exposta ao LLM é limitada.
"""

from unittest.mock import MagicMock

import pytest

from agents.graph import AgentGraph, NextDecision
from agents.report import DiagnosisReport


class FakeToolMessage:
    """Simulates the LLM's response when it decides to call one or more tools"""

    content = ""

    def __init__(self, calls):
        self.tool_calls = [
            {"name": name, "args": args or {}, "id": f"call_{i}"}
            for i, (name, args) in enumerate(calls)
        ]


class FakePlainMessage:
    """Simulates a plain-text LLM response (analysis or final answer)"""

    def __init__(self, text):
        self.content = text


def make_fake_llm(calls=(("memoria_livre", None),), needs_more_sequence=(False,)):
    """Mock LLM. `calls` é a lista de (tool, args) devolvida por decide_tool."""
    fake_llm = MagicMock()
    fake_llm.bind_tools.return_value = fake_llm

    def fake_invoke(messages, stream=False):
        system_text = messages[0].content
        if "escolher" in system_text:  # SYSTEM_CHOICE
            return FakeToolMessage(calls)
        return FakePlainMessage("Análise fake.")

    fake_llm.invoke.side_effect = fake_invoke

    decisions = iter(needs_more_sequence)

    def fake_structured_invoke(messages, **kwargs):
        return NextDecision(needs_more=next(decisions, False), reason="motivo fake")

    fake_structured_llm = MagicMock()
    fake_structured_llm.invoke.side_effect = fake_structured_invoke

    fake_report_llm = MagicMock()
    fake_report_llm.invoke.return_value = DiagnosisReport(
        interpretacao="Resposta final consolidada fake.",
        problema_detectado=False,
        severidade="nenhuma",
        recomendacao="Nenhuma ação necessária.",
        proximo_passo="Nenhum.",
    )

    def fake_with_structured_output(schema, **kwargs):
        return fake_report_llm if schema is DiagnosisReport else fake_structured_llm

    fake_llm.with_structured_output.side_effect = fake_with_structured_output

    return fake_llm


@pytest.fixture(autouse=True)
def no_subprocess(monkeypatch):
    """Nenhum teste deste módulo pode rodar comando de verdade."""
    monkeypatch.setattr(
        "agents.graph.execute",
        lambda command, timeout=None: {
            "success": True,
            "returncode": 0,
            "stdout": "saida fake",
            "stderr": "",
            "error": None,
        },
    )


@pytest.fixture(autouse=True)
def no_rag(monkeypatch):
    monkeypatch.setattr("agents.graph.search_playbook", lambda query: None)


@pytest.fixture
def build_graph(monkeypatch):
    """Devolve (graph, fake_llm) com o LLM mockado."""

    def _build(calls=(("memoria_livre", None),), needs_more_sequence=(False,), **kwargs):
        fake_llm = make_fake_llm(calls, needs_more_sequence)
        monkeypatch.setattr("agents.graph.get_llm", lambda *a, **k: fake_llm)
        return AgentGraph(**kwargs), fake_llm

    return _build


# ---------- memória de conversa (Fase 4) ----------


def test_second_question_receives_context_from_the_first(build_graph):
    graph, fake_llm = build_graph()

    graph.diagnose("como está a memória?")
    graph.diagnose("e os processos, tem algo consumindo muito?")

    chamadas_decide_tool = [
        c for c in fake_llm.invoke.call_args_list if "escolher" in c.args[0][0].content
    ]
    prompt_humano = chamadas_decide_tool[-1].args[0][1].content

    assert "como está a memória?" in prompt_humano
    assert "Resposta final consolidada fake." in prompt_humano


def test_tool_from_previous_question_can_be_chosen_again(build_graph):
    """'executed' é por pergunta, não por sessão -- sem isso, memoria_livre
    nunca mais seria escolhida depois da primeira pergunta."""
    graph, _ = build_graph()

    graph.diagnose("como está a memória?")
    resultado_2 = graph.diagnose("como está a memória agora?")

    assert [s["tool"] for s in resultado_2.history] == ["memoria_livre"]


def test_conversation_window_is_limited(build_graph):
    """Com max_conversation_turns=1, só a pergunta imediatamente anterior
    entra no prompt -- as mais antigas saem da janela."""
    graph, fake_llm = build_graph(max_conversation_turns=1)

    graph.diagnose("pergunta numero 0")
    graph.diagnose("pergunta numero 1")
    graph.diagnose("pergunta numero 2")

    prompt_humano = (
        [c for c in fake_llm.invoke.call_args_list if "escolher" in c.args[0][0].content][-1]
        .args[0][1]
        .content
    )

    assert "pergunta numero 1" in prompt_humano
    assert "pergunta numero 0" not in prompt_humano


def test_final_answer_is_rendered_from_the_report(build_graph):
    graph, _ = build_graph()
    resultado = graph.diagnose("como está a memória?")

    assert resultado.final_answer.startswith("[OK] Resposta final consolidada fake.")
    assert isinstance(resultado.report, DiagnosisReport)
    assert resultado.report.severidade == "nenhuma"


def test_finalize_uses_the_report_schema(build_graph):
    graph, fake_llm = build_graph()
    graph.diagnose("como está a memória?")

    report_llm = fake_llm.with_structured_output(DiagnosisReport)
    system = report_llm.invoke.call_args.args[0][0].content
    assert "Escreva a resposta final" in system


def test_memory_keeps_only_the_interpretation(build_graph):
    graph, _ = build_graph()
    graph.diagnose("como está a memória?")

    assert graph.conversation[-1]["resposta"] == "Resposta final consolidada fake."


def test_report_failure_falls_back_to_contingency_text(build_graph):
    graph, fake_llm = build_graph()
    fake_llm.with_structured_output(DiagnosisReport).invoke.side_effect = Exception(
        "schema inválido"
    )

    resultado = graph.diagnose("como está a memória?")

    assert resultado.report is None
    assert resultado.final_answer.startswith("Não consegui redigir a resposta final")
    assert "$ free -h" in resultado.final_answer
    assert graph.conversation[-1]["resposta"] == resultado.final_answer


def test_no_investigation_means_no_report(build_graph):
    graph, _ = build_graph(calls=())
    resultado = graph.diagnose("apaga tudo aí")

    assert resultado.report is None
    assert "Tente reformular" in resultado.final_answer


def test_empty_report_is_retried(build_graph):
    graph, fake_llm = build_graph()
    report_llm = fake_llm.with_structured_output(DiagnosisReport)
    report_llm.invoke.side_effect = [None, report_llm.invoke.return_value]

    resultado = graph.diagnose("como está a memória?")

    assert resultado.report is not None
    assert report_llm.invoke.call_count == 2


def _finalize_prompt(fake_llm) -> str:
    report_llm = fake_llm.with_structured_output(DiagnosisReport)
    content: str = report_llm.invoke.call_args.args[0][1].content
    return content


@pytest.fixture
def output_with_alert(monkeypatch):
    monkeypatch.setattr(
        "agents.graph.execute",
        lambda command, timeout=None: {
            "success": True,
            "returncode": 0,
            "stderr": "",
            "error": None,
            "stdout": "Filesystem Size Used Avail Use% Mounted on\n/dev/sda1 50G 48G 2G 96% /",
        },
    )


@pytest.fixture
def queries(monkeypatch):
    feitas = []

    def recording_search_playbook(query):
        feitas.append(query)
        return "PLAYBOOK FAKE: rode df -h."

    monkeypatch.setattr("agents.graph.search_playbook", recording_search_playbook)
    return feitas


def test_playbook_appears_in_the_finalize_prompt(build_graph, output_with_alert, queries):
    graph, fake_llm = build_graph(calls=(("espaco_disco", None),))
    graph.diagnose("o disco está cheio?")

    assert "PLAYBOOK FAKE" in _finalize_prompt(fake_llm)


def test_without_alerts_rag_is_not_queried(build_graph, queries):
    graph, fake_llm = build_graph()
    graph.diagnose("como está a memória?")

    assert queries == []
    assert "runbook" not in _finalize_prompt(fake_llm).lower()


def test_playbook_search_includes_investigation_alerts(build_graph, output_with_alert, queries):
    graph, _ = build_graph(calls=(("espaco_disco", None),))
    graph.diagnose("o disco está cheio?")

    assert queries == ["o disco está cheio? disco_acima_de_90%"]


def test_retrieve_playbook_does_not_run_without_investigation(build_graph, queries):
    graph, _ = build_graph(calls=())
    graph.diagnose("apaga tudo aí")

    assert queries == []


def test_search_failure_does_not_break_the_question(build_graph, output_with_alert, monkeypatch):
    def broken_search(query):
        raise ConnectionError("DMR fora do ar")

    monkeypatch.setattr("agents.graph.search_playbook", broken_search)
    graph, fake_llm = build_graph(calls=(("espaco_disco", None),))

    resultado = graph.diagnose("o disco está cheio?")

    assert resultado.report is not None
    assert "runbook" not in _finalize_prompt(fake_llm).lower()


def test_report_in_checkpoint_without_unregistered_type_warning(build_graph, caplog):
    graph, _ = build_graph()
    serde = graph.checkpointer.serde
    relatorio = DiagnosisReport(
        interpretacao="x",
        problema_detectado=False,
        severidade="nenhuma",
        recomendacao="Nenhuma ação necessária.",
        proximo_passo="Nenhum.",
    )

    with caplog.at_level("WARNING"):
        volta = serde.loads_typed(serde.dumps_typed({"report": relatorio}))

    assert volta["report"] == relatorio
    assert "unregistered type" not in caplog.text


def test_extra_round_without_new_tool_still_queries_rag(build_graph, output_with_alert, queries):
    graph, _ = build_graph(calls=(("espaco_disco", None),), needs_more_sequence=(True,))
    graph.diagnose("o disco está cheio?")

    assert queries == ["o disco está cheio? disco_acima_de_90%"]


def test_start_pauses_on_high_command_and_returns_pending(build_graph):
    graph, _ = build_graph(calls=(("ping", {"host": "8.8.8.8"}),))

    resultado = graph.start("o ip 8.8.8.8 está respondendo?")

    assert resultado.thread_id
    assert [c["name"] for c in resultado.pending] == ["ping"]
    assert resultado.pending[0]["comando"] == "ping -c 4 8.8.8.8"
    assert resultado.report is None
    assert graph.conversation == []


def test_resume_approved_runs_and_finishes(build_graph):
    graph, _ = build_graph(calls=(("ping", {"host": "8.8.8.8"}),))
    pausado = graph.start("o ip 8.8.8.8 está respondendo?")

    resultado = graph.resume(pausado.thread_id, "s")

    assert resultado.pending == []
    assert [s["tool"] for s in resultado.history] == ["ping"]
    assert resultado.report is not None


def test_resume_rejected_does_not_run(build_graph):
    graph, _ = build_graph(calls=(("ping", {"host": "8.8.8.8"}),))
    pausado = graph.start("o ip 8.8.8.8 está respondendo?")

    resultado = graph.resume(pausado.thread_id, "n")

    assert resultado.history == []
    assert resultado.error is not None
    assert "não confirmada" in resultado.error


def test_resume_with_unknown_id_raises_lookup_error(build_graph):
    graph, _ = build_graph()

    with pytest.raises(LookupError):
        graph.resume("id-que-nao-existe", "s")


def test_resume_cannot_be_repeated(build_graph):
    graph, _ = build_graph(calls=(("ping", {"host": "8.8.8.8"}),))
    pausado = graph.start("o ip 8.8.8.8 está respondendo?")
    graph.resume(pausado.thread_id, "s")

    with pytest.raises(LookupError):
        graph.resume(pausado.thread_id, "s")


def test_start_uses_given_conversation_without_changing_the_instance(build_graph):
    graph, fake_llm = build_graph()
    conversa = [{"pergunta": "pergunta de outra sessão", "resposta": "Normal."}]

    graph.start("e os processos?", conversa)

    prompt_humano = (
        [c for c in fake_llm.invoke.call_args_list if "escolher" in c.args[0][0].content][-1]
        .args[0][1]
        .content
    )
    assert "pergunta de outra sessão" in prompt_humano
    assert graph.conversation == []
