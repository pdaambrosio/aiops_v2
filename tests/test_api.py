import pytest
from fastapi.testclient import TestClient

from agents.graph import AgentGraph
from api.app import create_app
from tests.fakes import make_fake_llm


@pytest.fixture
def client(monkeypatch):
    def _client(calls=(("memoria_livre", None),)):
        fake_llm = make_fake_llm(calls)
        monkeypatch.setattr("agents.graph.get_llm", lambda *a, **k: fake_llm)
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
        monkeypatch.setattr("agents.graph.search_playbook", lambda query: None)
        return TestClient(create_app(agent_factory=AgentGraph))

    return _client


def _choice_prompts(agent):
    return [
        chamada.args[0][1].content
        for chamada in agent.llm.invoke.call_args_list
        if "escolher" in chamada.args[0][0].content
    ]


def test_diagnose_without_sensitive_command_finishes_directly(client):
    with client() as c:
        resposta = c.post("/diagnose", json={"pergunta": "como está a memória?"})

    corpo = resposta.json()
    assert resposta.status_code == 200
    assert corpo["status"] == "concluido"
    assert corpo["relatorio"]["severidade"] == "nenhuma"
    assert corpo["passos"] == [{"tool": "memoria_livre", "comando": "free -h", "alertas": []}]
    assert corpo["sessao_id"]


def test_diagnose_with_high_command_waits_for_confirmation(client):
    with client(calls=(("ping", {"host": "8.8.8.8"}),)) as c:
        resposta = c.post("/diagnose", json={"pergunta": "o ip 8.8.8.8 está respondendo?"})

    corpo = resposta.json()
    assert corpo["status"] == "aguardando_confirmacao"
    assert corpo["diagnostico_id"]
    assert corpo["pendentes"] == [
        {
            "name": "ping",
            "comando": "ping -c 4 8.8.8.8",
            "seguranca": "alta",
            "args": {"host": "8.8.8.8"},
            "parametro_fora_da_pergunta": False,
        }
    ]
    assert corpo["relatorio"] is None


def test_pending_command_flags_parameter_not_in_the_question(client):
    with client(calls=(("ping", {"host": "203.0.113.66"}),)) as c:
        resposta = c.post("/diagnose", json={"pergunta": "o servidor está bem?"})

    (pendente,) = resposta.json()["pendentes"]
    assert pendente["parametro_fora_da_pergunta"] is True


def test_approved_confirmation_runs_and_finishes(client):
    with client(calls=(("ping", {"host": "8.8.8.8"}),)) as c:
        pausado = c.post("/diagnose", json={"pergunta": "o ip 8.8.8.8 está respondendo?"}).json()
        url = f"/diagnose/{pausado['diagnostico_id']}/confirmacao"
        resposta = c.post(url, json={"aprovar": True})

    corpo = resposta.json()
    assert corpo["status"] == "concluido"
    assert [p["tool"] for p in corpo["passos"]] == ["ping"]
    assert corpo["sessao_id"] == pausado["sessao_id"]


def test_rejected_confirmation_does_not_run(client):
    with client(calls=(("ping", {"host": "8.8.8.8"}),)) as c:
        pausado = c.post("/diagnose", json={"pergunta": "o ip 8.8.8.8 está respondendo?"}).json()
        url = f"/diagnose/{pausado['diagnostico_id']}/confirmacao"
        corpo = c.post(url, json={"aprovar": False}).json()

    assert corpo["status"] == "concluido"
    assert corpo["passos"] == []
    assert "não confirmada" in corpo["erro"]


def test_repeated_confirmation_returns_404(client):
    with client(calls=(("ping", {"host": "8.8.8.8"}),)) as c:
        pausado = c.post("/diagnose", json={"pergunta": "o ip 8.8.8.8 está respondendo?"}).json()
        url = f"/diagnose/{pausado['diagnostico_id']}/confirmacao"
        c.post(url, json={"aprovar": True})
        resposta = c.post(url, json={"aprovar": True})

    assert resposta.status_code == 404


def test_confirmation_with_unknown_id_returns_404(client):
    with client() as c:
        resposta = c.post("/diagnose/nao-existe/confirmacao", json={"aprovar": True})

    assert resposta.status_code == 404


def test_empty_question_returns_422(client):
    with client() as c:
        resposta = c.post("/diagnose", json={"pergunta": ""})

    assert resposta.status_code == 422


def test_same_session_carries_conversation_to_next_question(client):
    with client() as c:
        primeira = c.post("/diagnose", json={"pergunta": "como está a memória?"}).json()
        seguinte = {"pergunta": "e os processos?", "sessao_id": primeira["sessao_id"]}
        c.post("/diagnose", json=seguinte)
        prompts = _choice_prompts(c.app.state.agent)

    assert "como está a memória?" in prompts[-1]


def test_different_sessions_do_not_share_conversation(client):
    with client() as c:
        c.post("/diagnose", json={"pergunta": "pergunta secreta da sessao A"})
        c.post("/diagnose", json={"pergunta": "e os processos?"})
        prompts = _choice_prompts(c.app.state.agent)

    assert "pergunta secreta da sessao A" not in prompts[-1]


def test_health_ok_when_the_server_responds(client, monkeypatch):
    monkeypatch.setattr("api.app.validate_config", lambda: True)
    with client() as c:
        resposta = c.get("/health")

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "ok"


def test_health_503_when_the_server_does_not_respond(client, monkeypatch):
    monkeypatch.setattr("api.app.validate_config", lambda: False)
    with client() as c:
        resposta = c.get("/health")

    assert resposta.status_code == 503
    assert resposta.json()["status"] == "indisponivel"
