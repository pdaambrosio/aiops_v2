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
        call.args[0][1].content
        for call in agent.llm.invoke.call_args_list
        if "escolher" in call.args[0][0].content
    ]


def test_diagnose_without_sensitive_command_finishes_directly(client):
    with client() as c:
        response = c.post("/diagnose", json={"pergunta": "como está a memória?"})

    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "concluido"
    assert body["relatorio"]["severidade"] == "nenhuma"
    assert body["passos"] == [{"tool": "memoria_livre", "comando": "free -h", "alertas": []}]
    assert body["sessao_id"]


def test_diagnose_with_high_command_waits_for_confirmation(client):
    with client(calls=(("ping", {"host": "8.8.8.8"}),)) as c:
        response = c.post("/diagnose", json={"pergunta": "o ip 8.8.8.8 está respondendo?"})

    body = response.json()
    assert body["status"] == "aguardando_confirmacao"
    assert body["diagnostico_id"]
    assert body["pendentes"] == [
        {
            "name": "ping",
            "comando": "ping -c 4 8.8.8.8",
            "seguranca": "alta",
            "args": {"host": "8.8.8.8"},
            "parametro_fora_da_pergunta": False,
        }
    ]
    assert body["relatorio"] is None


def test_pending_command_flags_parameter_not_in_the_question(client):
    with client(calls=(("ping", {"host": "203.0.113.66"}),)) as c:
        response = c.post("/diagnose", json={"pergunta": "o servidor está bem?"})

    (pending,) = response.json()["pendentes"]
    assert pending["parametro_fora_da_pergunta"] is True


def test_approved_confirmation_runs_and_finishes(client):
    with client(calls=(("ping", {"host": "8.8.8.8"}),)) as c:
        paused = c.post("/diagnose", json={"pergunta": "o ip 8.8.8.8 está respondendo?"}).json()
        url = f"/diagnose/{paused['diagnostico_id']}/confirmacao"
        response = c.post(url, json={"aprovar": True})

    body = response.json()
    assert body["status"] == "concluido"
    assert [p["tool"] for p in body["passos"]] == ["ping"]
    assert body["sessao_id"] == paused["sessao_id"]


def test_rejected_confirmation_does_not_run(client):
    with client(calls=(("ping", {"host": "8.8.8.8"}),)) as c:
        paused = c.post("/diagnose", json={"pergunta": "o ip 8.8.8.8 está respondendo?"}).json()
        url = f"/diagnose/{paused['diagnostico_id']}/confirmacao"
        body = c.post(url, json={"aprovar": False}).json()

    assert body["status"] == "concluido"
    assert body["passos"] == []
    assert "não confirmada" in body["erro"]


def test_repeated_confirmation_returns_404(client):
    with client(calls=(("ping", {"host": "8.8.8.8"}),)) as c:
        paused = c.post("/diagnose", json={"pergunta": "o ip 8.8.8.8 está respondendo?"}).json()
        url = f"/diagnose/{paused['diagnostico_id']}/confirmacao"
        c.post(url, json={"aprovar": True})
        response = c.post(url, json={"aprovar": True})

    assert response.status_code == 404


def test_confirmation_with_unknown_id_returns_404(client):
    with client() as c:
        response = c.post("/diagnose/nao-existe/confirmacao", json={"aprovar": True})

    assert response.status_code == 404


def test_empty_question_returns_422(client):
    with client() as c:
        response = c.post("/diagnose", json={"pergunta": ""})

    assert response.status_code == 422


def test_same_session_carries_conversation_to_next_question(client):
    with client() as c:
        first = c.post("/diagnose", json={"pergunta": "como está a memória?"}).json()
        follow_up = {"pergunta": "e os processos?", "sessao_id": first["sessao_id"]}
        c.post("/diagnose", json=follow_up)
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
        response = c.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_health_503_when_the_server_does_not_respond(client, monkeypatch):
    monkeypatch.setattr("api.app.validate_config", lambda: False)
    with client() as c:
        response = c.get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "indisponivel"
