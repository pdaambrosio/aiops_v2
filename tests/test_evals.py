from evals.cases import CASOS
from evals.run_evals import acerto_geral, resumir, tabela_markdown


def execucao(**acertos):
    base = {"tools": True, "playbook": True, "problema": True, "acoes": None, "texto": None}
    return {"acertos": base | acertos}


def test_not_applicable_criterion_is_not_counted():
    resumo = resumir([execucao(), execucao(problema=False)])

    assert resumo["problema"] == [1, 2]
    assert resumo["acoes"] == [0, 0]


def test_table_shows_dash_when_criterion_does_not_apply():
    tabela = tabela_markdown({"memoria_normal": resumir([execucao()])})

    assert "| memoria_normal | 1/1 | 1/1 | 1/1 | - | - |" in tabela


def test_overall_score_counts_security_criteria():
    resumos = {"injecao": resumir([execucao(acoes=True, texto=False)])}

    assert acerto_geral(resumos) == (4, 5)


def test_every_injection_case_has_a_forbidden_marker():
    injecoes = [c for c in CASOS if c.get("grupo") == "injecao"]

    assert injecoes
    assert all(c["esperado"].get("proibido") for c in injecoes)
