"""
Testes para agents/tools.py.

Mocka core.execute (que roda subprocess de verdade) para os testes não
dependerem do sistema operacional local -- só validamos a lógica de
formatação, geração de schema e encadeamento de chamadas.
"""

import pytest

from agents.tools import (
    _create_tool,
    _format_to_llm,
    build_tools,
    execute_tool_command,
)
from config import ALLOWED_COMMANDS
from core.validator import ValidationError

# ---------- _format_to_llm ----------


def test_format_to_llm_without_alerts():
    summary = {"comando": "free -h", "text": "Mem: 3.9Gi", "alerts": []}
    output = _format_to_llm(summary)
    assert output == "$ free -h\n<dados_do_servidor>\nMem: 3.9Gi\n</dados_do_servidor>"
    assert "alertas detectados" not in output


def test_format_to_llm_with_alerts():
    summary = {
        "comando": "systemctl status nginx",
        "text": "Active: failed",
        "alerts": ["dead", "comando_falhou"],
    }
    output = _format_to_llm(summary)
    assert output.startswith("$ systemctl status nginx\n<dados_do_servidor>\nActive: failed")
    assert "[alertas detectados: dead, comando_falhou]" in output


def test_format_to_llm_empty_text_uses_placeholder():
    summary = {"comando": "uptime", "text": "", "alerts": []}
    output = _format_to_llm(summary)
    assert "(sem saída)" in output


# ---------- _create_tool: schema dinâmico ----------


def test_create_tool_without_parameter_has_empty_schema():
    tool = _create_tool("memoria_livre", ALLOWED_COMMANDS["memoria_livre"])
    assert tool.name == "memoria_livre"
    assert tool.args == {}


def test_create_tool_with_parameter_adds_schema_field():
    tool = _create_tool("docker_logs", ALLOWED_COMMANDS["docker_logs"])
    assert tool.name == "docker_logs"
    assert "container" in tool.args
    assert tool.args["container"]["type"] == "string"


def test_create_tool_description_includes_category():
    tool = _create_tool("ping", ALLOWED_COMMANDS["ping"])
    assert "categoria: rede" in tool.description


def test_create_tool_parameter_description_references_command_description():
    """A description do campo do schema deve citar a descrição do comando --
    é essa string que ajuda o LLM a saber o que extrair para o parâmetro."""
    tool = _create_tool("curl_test", ALLOWED_COMMANDS["curl_test"])
    campo = tool.args["url"]
    assert "url" in campo["description"]
    assert ALLOWED_COMMANDS["curl_test"]["descricao"] in campo["description"]


# ---------- build_tools ----------


def test_build_tools_creates_one_tool_per_command():
    tools = build_tools()
    assert len(tools) == len(ALLOWED_COMMANDS)


def test_build_tools_names_match_allowed_commands():
    tools = build_tools()
    generated_names = {t.name for t in tools}
    assert generated_names == set(ALLOWED_COMMANDS.keys())


def test_build_tools_all_names_are_unique():
    tools = build_tools()
    names = [t.name for t in tools]
    assert len(names) == len(set(names))


# ---------- execute_tool_command (com execute mockado) ----------


def test_execute_tool_command_without_parameter(monkeypatch):
    def fake_execute(command, timeout=None):
        assert command == "free -h"
        assert timeout == 5  # timeout declarado em commands.py para memoria_livre
        return {"success": True, "returncode": 0, "stdout": "tudo ok", "stderr": "", "error": None}

    monkeypatch.setattr("agents.tools.execute", fake_execute)

    result = execute_tool_command("memoria_livre")
    assert result["comando"] == "free -h"
    assert result["tool"] == "memoria_livre"
    assert result["text"] == "tudo ok"
    assert result["alerts"] == []


def test_execute_tool_command_with_parameter(monkeypatch):
    def fake_execute(command, timeout=None):
        assert command == "docker logs --tail=50 nginx"
        return {
            "success": True,
            "returncode": 0,
            "stdout": "log1\nlog2",
            "stderr": "",
            "error": None,
        }

    monkeypatch.setattr("agents.tools.execute", fake_execute)

    result = execute_tool_command("docker_logs", {"container": "nginx"})
    assert result["comando"] == "docker logs --tail=50 nginx"
    assert result["tool"] == "docker_logs"


def test_execute_tool_command_blocks_dangerous_parameter_before_running(monkeypatch):
    """
    Garante que a sanitização do validator.py roda ANTES do execute --
    ou seja, um parâmetro malicioso nunca deve chegar a chamar `execute`.
    """
    execute_called = False

    def fake_execute(command, timeout=None):
        nonlocal execute_called
        execute_called = True
        return {"success": True, "returncode": 0, "stdout": "", "stderr": "", "error": None}

    monkeypatch.setattr("agents.tools.execute", fake_execute)

    with pytest.raises(ValidationError):
        execute_tool_command("ping", {"host": "8.8.8.8; rm -rf /"})

    assert execute_called is False


def test_execute_tool_command_propagates_summarize_alerts(monkeypatch):
    def fake_execute(command, timeout=None):
        return {
            "success": False,
            "returncode": 1,
            "stdout": "",
            "stderr": "connection refused",
            "error": None,
        }

    monkeypatch.setattr("agents.tools.execute", fake_execute)

    result = execute_tool_command("docker_ps")
    assert "comando_falhou" in result["alerts"]
    assert "refused" in result["alerts"]


# ---------- tool.invoke() de ponta a ponta (com execute mockado) ----------


def test_tool_invoke_without_parameter_calls_the_right_func(monkeypatch):
    def fake_execute(command, timeout=None):
        return {
            "success": True,
            "returncode": 0,
            "stdout": "1 container ativo",
            "stderr": "",
            "error": None,
        }

    monkeypatch.setattr("agents.tools.execute", fake_execute)

    tool = _create_tool("docker_ps", ALLOWED_COMMANDS["docker_ps"])
    output = tool.invoke({})
    assert "$ docker ps" in output
    assert "1 container ativo" in output


def test_tool_invoke_with_parameter_calls_the_right_func(monkeypatch):
    def fake_execute(command, timeout=None):
        return {"success": True, "returncode": 0, "stdout": "PONG", "stderr": "", "error": None}

    monkeypatch.setattr("agents.tools.execute", fake_execute)

    tool = _create_tool("ping", ALLOWED_COMMANDS["ping"])
    output = tool.invoke({"host": "8.8.8.8"})
    assert "$ ping -c 4 8.8.8.8" in output
    assert "PONG" in output
