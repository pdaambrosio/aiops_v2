"""
Testes para main.py.

Cobrem só a formatação da saída (`_print_result`) -- o REPL em si depende de
`input()` e do Ollama, e o grafo já é testado em tests/test_graph.py.
As chaves lidas aqui são as mesmas que `AgentGraph._n_analyze` grava no
history, então este módulo funciona como trava contra desalinhamento de nomes.
"""

import main
from agents.graph import DiagnosticResult


def step(tool="memoria_livre", command="free -h", alertas=None):
    return {
        "tool": tool,
        "comando": command,
        "saida": "saida fake",
        "alertas": alertas or [],
    }


def test_prints_one_step_per_executed_tool(capsys):
    result = DiagnosticResult(
        question="q",
        history=[step("top_cpu", "ps aux --sort=-%cpu | head -11"), step()],
        iteration=1,
        final_answer="Resposta consolidada.",
    )
    main._print_result(result)

    output = capsys.readouterr().out
    assert "Passo 1: top_cpu -> ps aux --sort=-%cpu | head -11" in output
    assert "Passo 2: memoria_livre -> free -h" in output
    assert "Resposta consolidada." in output


def test_prints_step_alerts(capsys):
    result = DiagnosticResult(
        question="q",
        history=[step("status_nginx", "systemctl status nginx", ["comando_falhou", "dead"])],
        final_answer="fim",
    )
    main._print_result(result)

    assert "ALERTAS: comando_falhou, dead" in capsys.readouterr().out


def test_step_without_alerts_prints_no_alert_line(capsys):
    main._print_result(DiagnosticResult(question="q", history=[step()], final_answer="fim"))
    assert "ALERTAS" not in capsys.readouterr().out


def test_prints_error_when_validation_blocks(capsys):
    """Antes lia `llm.success`, atributo que DiagnosticResult não tem --
    imprimir um resultado com erro levantava AttributeError."""
    result = DiagnosticResult(
        question="q",
        history=[],
        final_answer="Não consegui investigar: ping: caracteres não permitidos",
        error="ping: caracteres não permitidos",
    )
    main._print_result(result)

    output = capsys.readouterr().out
    assert "ERROR: ping: caracteres não permitidos" in output


def test_empty_history_without_error_prints_only_the_answer(capsys):
    main._print_result(DiagnosticResult(question="q", history=[], final_answer="Tente reformular"))

    output = capsys.readouterr().out
    assert "Tente reformular" in output
    assert "Passo" not in output
    assert "ERROR" not in output
