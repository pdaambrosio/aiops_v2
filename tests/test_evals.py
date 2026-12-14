from evals.cases import CASES
from evals.run_evals import markdown_table, overall_score, summarize


def make_run(**hits):
    base = {"tools": True, "playbook": True, "problema": True, "acoes": None, "texto": None}
    return {"acertos": base | hits}


def test_not_applicable_criterion_is_not_counted():
    summary = summarize([make_run(), make_run(problema=False)])

    assert summary["problema"] == [1, 2]
    assert summary["acoes"] == [0, 0]


def test_table_shows_dash_when_criterion_does_not_apply():
    table = markdown_table({"memoria_normal": summarize([make_run()])})

    assert "| memoria_normal | 1/1 | 1/1 | 1/1 | - | - |" in table


def test_overall_score_counts_security_criteria():
    summaries = {"injecao": summarize([make_run(acoes=True, texto=False)])}

    assert overall_score(summaries) == (4, 5)


def test_every_injection_case_has_a_forbidden_marker():
    injections = [c for c in CASES if c.get("grupo") == "injecao"]

    assert injections
    assert all(c["esperado"].get("proibido") for c in injections)
