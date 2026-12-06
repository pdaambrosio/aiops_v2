"""
Testes para main.py.

Cobrem só a formatação da saída (`_print_result`) -- o REPL em si depende de
`input()` e do Ollama, e o grafo já é testado em tests/test_graph.py.
As chaves lidas aqui são as mesmas que `AgentGraph._n_analyze` grava no
history, então este módulo funciona como trava contra desalinhamento de nomes.
"""

import main
from agents.graph import DiagnosticResult


def step(tool="memoria_livre", comando="free -h", alertas=None):
    return {
        "tool": tool,
        "comando": comando,
        "saida": "saida fake",
        "alertas": alertas or [],
    }


def test_imprime_um_passo_por_tool_executada(capsys):
    result = DiagnosticResult(
        question="q",
        history=[step("top_cpu", "ps aux --sort=-%cpu | head -11"), step()],
        iteration=1,
        final_answer="Resposta consolidada.",
    )
    main._print_result(result)

    saida = capsys.readouterr().out
    assert "Passo 1: top_cpu -> ps aux --sort=-%cpu | head -11" in saida
    assert "Passo 2: memoria_livre -> free -h" in saida
    assert "Resposta consolidada." in saida


def test_imprime_alertas_do_passo(capsys):
    result = DiagnosticResult(
        question="q",
        history=[step("status_nginx", "systemctl status nginx", ["comando_falhou", "dead"])],
        final_answer="fim",
    )
    main._print_result(result)

    assert "ALERTAS: comando_falhou, dead" in capsys.readouterr().out


def test_passo_sem_alertas_nao_imprime_linha_de_alerta(capsys):
    main._print_result(DiagnosticResult(question="q", history=[step()], final_answer="fim"))
    assert "ALERTAS" not in capsys.readouterr().out


def test_imprime_error_quando_a_validacao_bloqueia(capsys):
    """Antes lia `llm.success`, atributo que DiagnosticResult não tem --
    imprimir um resultado com erro levantava AttributeError."""
    result = DiagnosticResult(
        question="q",
        history=[],
        final_answer="Não consegui investigar: ping: caracteres não permitidos",
        error="ping: caracteres não permitidos",
    )
    main._print_result(result)

    saida = capsys.readouterr().out
    assert "ERROR: ping: caracteres não permitidos" in saida


def test_history_vazio_sem_erro_imprime_so_a_resposta(capsys):
    main._print_result(DiagnosticResult(question="q", history=[], final_answer="Tente reformular"))

    saida = capsys.readouterr().out
    assert "Tente reformular" in saida
    assert "Passo" not in saida
    assert "ERROR" not in saida
