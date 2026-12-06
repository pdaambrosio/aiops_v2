"""
Testes para agents/agent.py.

O LLM é substituído por um fake (FakeLLM) para os testes não dependerem do
Ollama rodando localmente, e execute_tool_command é mockado para não rodar
subprocess de verdade. O que validamos aqui é a *lógica de decisão* do agente:
qual caminho ele toma quando o LLM não escolhe tool, quando escolhe uma tool
fora da whitelist, quando a validação bloqueia, e o caminho feliz.
"""
from types import SimpleNamespace

import pytest

from agents import agent as agent_module
from agents.agent import DiagnosticAgent, DiagnosticResult
from agents.prompts import SYSTEM_ANALYSIS, SYSTEM_CHOICE, setup_human_analysis
from config import ALLOWED_COMMANDS
from core import ValidationError


# ---------- fakes / fixtures ----------

class FakeBoundLLM:
    """Simula o retorno de llm.bind_tools(tools)."""

    def __init__(self, parent):
        self.parent = parent

    def invoke(self, messages):
        self.parent.select_messages = messages
        return SimpleNamespace(tool_calls=self.parent.tool_calls)


class FakeLLM:
    """Simula o ChatOllama: registra o que recebeu e devolve respostas fixas."""

    def __init__(self, tool_calls=None, content="Analise do modelo."):
        self.tool_calls = tool_calls
        self.content = content
        self.bound_tools = None
        self.select_messages = None
        self.analysis_messages = None
        self.analysis_calls = 0

    def bind_tools(self, tools):
        self.bound_tools = tools
        return FakeBoundLLM(self)

    def invoke(self, messages):
        """Caminho de análise -- chamado direto no self.llm, sem tools."""
        self.analysis_messages = messages
        self.analysis_calls += 1
        return SimpleNamespace(content=self.content)


def summary(comando="free -h", text="Mem: 3.9Gi", alerts=None):
    """Monta um retorno de execute_tool_command igual ao de summarize_result."""
    return {
        "comando": comando,
        "tool": "memoria_livre",
        "text": text,
        "alerts": alerts if alerts is not None else [],
        "success": True,
    }


@pytest.fixture
def make_agent(monkeypatch):
    """Cria um DiagnosticAgent com LLM fake, devolvendo (agente, fake_llm)."""

    def _make(tool_calls=None, content="Analise do modelo."):
        fake = FakeLLM(tool_calls=tool_calls, content=content)
        monkeypatch.setattr(agent_module, "get_llm", lambda *a, **k: fake)
        return DiagnosticAgent(), fake

    return _make


@pytest.fixture
def fake_execute(monkeypatch):
    """Mocka execute_tool_command e registra as chamadas recebidas."""
    calls = []

    def _install(return_value=None, raises=None):
        def _fake(name, parameter):
            calls.append((name, parameter))
            if raises is not None:
                raise raises
            return return_value if return_value is not None else summary()

        monkeypatch.setattr(agent_module, "execute_tool_command", _fake)
        return calls

    return _install


# ---------- DiagnosticResult ----------

def test_diagnostic_result_defaults():
    result = DiagnosticResult(question="e o disco?")
    assert result.question == "e o disco?"
    assert result.tool is None
    assert result.parameter == {}
    assert result.command is None
    assert result.output is None
    assert result.alerts == []
    assert result.analysis == ""
    assert result.error is None


def test_diagnostic_result_nao_compartilha_mutaveis_entre_instancias():
    """parameter/alerts usam default_factory -- duas instâncias não podem
    apontar para o mesmo dict/list."""
    a = DiagnosticResult(question="a")
    b = DiagnosticResult(question="b")
    a.parameter["container"] = "nginx"
    a.alerts.append("dead")
    assert b.parameter == {}
    assert b.alerts == []


# ---------- __init__ ----------

def test_init_faz_bind_de_todas_as_tools_da_whitelist(make_agent):
    agente, fake = make_agent()
    assert {t.name for t in fake.bound_tools} == set(ALLOWED_COMMANDS.keys())
    assert agente.llm is fake
    assert isinstance(agente.llm_with_tools, FakeBoundLLM)


# ---------- _select_tool ----------

def test_select_tool_monta_system_choice_e_pergunta(make_agent):
    agente, fake = make_agent(tool_calls=[{"name": "docker_ps", "args": {}}])

    tool_calls = agente._select_tool("os containers estão rodando?")

    assert tool_calls == [{"name": "docker_ps", "args": {}}]
    system, human = fake.select_messages
    assert system.content == SYSTEM_CHOICE
    assert human.content == "os containers estão rodando?"


def test_select_tool_devolve_lista_vazia_quando_tool_calls_e_none(make_agent):
    agente, _ = make_agent(tool_calls=None)
    assert agente._select_tool("bom dia") == []


def test_select_tool_usa_llm_com_tools_e_nao_o_llm_puro(make_agent):
    """A escolha da tool precisa passar pelo llm_with_tools; se fosse no
    self.llm o modelo não veria as tools disponíveis."""
    agente, fake = make_agent(tool_calls=[{"name": "docker_ps", "args": {}}])
    agente._select_tool("e os containers?")
    assert fake.analysis_calls == 0
    assert fake.select_messages is not None


# ---------- _analyze ----------

def test_analyze_monta_system_analysis_e_mensagem_humana(make_agent):
    agente, fake = make_agent(content="Memória saudável.")

    analise = agente._analyze("e a memória?", "memoria_livre", "$ free -h\nMem: 3.9Gi")

    assert analise == "Memória saudável."
    system, human = fake.analysis_messages
    assert system.content == SYSTEM_ANALYSIS
    assert human.content == setup_human_analysis(
        "e a memória?", "memoria_livre", "$ free -h\nMem: 3.9Gi"
    )


# ---------- diagnose: LLM não escolheu tool ----------

def test_diagnose_sem_tool_calls_retorna_erro_e_nao_executa_nada(make_agent, fake_execute):
    calls = fake_execute()
    agente, fake = make_agent(tool_calls=[])

    result = agente.diagnose("qual a capital da França?")

    assert result.tool is None
    assert result.command is None
    assert result.output is None
    assert "não escolheu nenhuma ferramenta" in result.error
    assert "reformular" in result.analysis
    assert calls == []
    assert fake.analysis_calls == 0


# ---------- diagnose: tool fora da whitelist ----------

def test_diagnose_tool_fora_da_whitelist_nao_executa_comando(make_agent, fake_execute):
    calls = fake_execute()
    agente, fake = make_agent(tool_calls=[{"name": "rm_rf_slash", "args": {}}])

    result = agente.diagnose("apaga tudo aí")

    assert result.tool == "rm_rf_slash"
    assert result.error == "Tool rm_rf_slash fora da whitelist"
    assert result.analysis == "A ferramenta escolhida não é permitida."
    assert result.command is None
    assert calls == []
    assert fake.analysis_calls == 0


# ---------- diagnose: validação bloqueou ----------

def test_diagnose_validation_error_virou_erro_no_resultado(make_agent, fake_execute):
    fake_execute(raises=ValidationError("Parâmetro 'x; rm -rf /' contém caracteres não permitidos"))
    agente, fake = make_agent(tool_calls=[{"name": "ping", "args": {"host": "x; rm -rf /"}}])

    result = agente.diagnose("dá um ping aí")

    assert "caracteres não permitidos" in result.error
    assert result.analysis == "A ferramenta escolhida não é permitida."
    assert result.command is None
    assert result.output is None
    assert result.alerts == []
    assert fake.analysis_calls == 0


def test_diagnose_nao_engole_excecao_inesperada(make_agent, fake_execute):
    """Só ValidationError é tratada -- outros erros devem propagar em vez de
    virar um diagnóstico silenciosamente vazio."""
    fake_execute(raises=RuntimeError("boom"))
    agente, _ = make_agent(tool_calls=[{"name": "docker_ps", "args": {}}])

    with pytest.raises(RuntimeError):
        agente.diagnose("e os containers?")


# ---------- diagnose: caminho feliz ----------

def test_diagnose_caminho_feliz_sem_parametro(make_agent, fake_execute):
    calls = fake_execute(return_value=summary())
    agente, fake = make_agent(
        tool_calls=[{"name": "memoria_livre", "args": {}}],
        content="A memória está saudável.",
    )

    result = agente.diagnose("como está a memória?")

    assert result.error is None
    assert result.tool == "memoria_livre"
    assert result.parameter == {}
    assert result.command == "free -h"
    assert result.output == "Mem: 3.9Gi"
    assert result.alerts == []
    assert result.analysis == "A memória está saudável."
    assert calls == [("memoria_livre", {})]


def test_diagnose_caminho_feliz_com_parametro(make_agent, fake_execute):
    calls = fake_execute(
        return_value=summary(comando="docker logs --tail=50 nginx", text="log1\nlog2")
    )
    agente, _ = make_agent(
        tool_calls=[{"name": "docker_logs", "args": {"container": "nginx"}}]
    )

    result = agente.diagnose("mostra os logs do nginx")

    assert result.tool == "docker_logs"
    assert result.parameter == {"container": "nginx"}
    assert result.command == "docker logs --tail=50 nginx"
    assert calls == [("docker_logs", {"container": "nginx"})]


def test_diagnose_propaga_alertas_do_summarize(make_agent, fake_execute):
    fake_execute(
        return_value=summary(
            comando="systemctl status nginx",
            text="Active: failed",
            alerts=["comando_falhou", "failed"],
        )
    )
    agente, _ = make_agent(tool_calls=[{"name": "status_nginx", "args": {}}])

    result = agente.diagnose("o nginx está de pé?")

    assert result.alerts == ["comando_falhou", "failed"]
    assert result.error is None  # alerta não é erro do agente


def test_diagnose_passa_observacao_formatada_para_o_analyze(make_agent, fake_execute):
    """O que chega ao LLM de análise é a saída de _format_to_llm -- com o
    comando prefixado e os alertas anexados."""
    fake_execute(
        return_value=summary(
            comando="systemctl status nginx",
            text="Active: failed",
            alerts=["comando_falhou", "failed"],
        )
    )
    agente, fake = make_agent(tool_calls=[{"name": "status_nginx", "args": {}}])

    agente.diagnose("o nginx está de pé?")

    _, human = fake.analysis_messages
    assert "$ systemctl status nginx" in human.content
    assert "Active: failed" in human.content
    assert "[alertas detectados: comando_falhou, failed]" in human.content
    assert "o nginx está de pé?" in human.content
    assert "status_nginx" in human.content


def test_diagnose_usa_apenas_a_primeira_tool_escolhida(make_agent, fake_execute):
    calls = fake_execute(return_value=summary())
    agente, _ = make_agent(
        tool_calls=[
            {"name": "memoria_livre", "args": {}},
            {"name": "docker_ps", "args": {}},
        ]
    )

    result = agente.diagnose("me dá um panorama do servidor")

    assert result.tool == "memoria_livre"
    assert len(calls) == 1


def test_diagnose_args_ausente_virou_dict_vazio(make_agent, fake_execute):
    calls = fake_execute(return_value=summary())
    agente, _ = make_agent(tool_calls=[{"name": "memoria_livre"}])

    result = agente.diagnose("como está a memória?")

    assert result.parameter == {}
    assert calls == [("memoria_livre", {})]


def test_diagnose_args_none_virou_dict_vazio(make_agent, fake_execute):
    calls = fake_execute(return_value=summary())
    agente, _ = make_agent(tool_calls=[{"name": "memoria_livre", "args": None}])

    result = agente.diagnose("como está a memória?")

    assert result.parameter == {}
    assert calls == [("memoria_livre", {})]


def test_diagnose_preserva_a_pergunta_original(make_agent, fake_execute):
    fake_execute(return_value=summary())
    agente, _ = make_agent(tool_calls=[{"name": "memoria_livre", "args": {}}])

    pergunta = "tá tudo bonito no servidor?"
    assert agente.diagnose(pergunta).question == pergunta
