from unittest.mock import MagicMock

from agents.graph import NextDecision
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
