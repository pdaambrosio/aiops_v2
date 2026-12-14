import pytest
from mcp import Client, MCPError
from mcp.types import ElicitResult, TextContent

from config import ALLOWED_COMMANDS
from mcp_server.server import criar_servidor

DF_CHEIO = "Filesystem Size Used Avail Use% Mounted on\n/dev/sda1 50G 48G 2G 96% /"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def executados(monkeypatch):
    comandos = []

    def execute_falso(command, timeout=None):
        comandos.append(command)
        return {"success": True, "returncode": 0, "stdout": DF_CHEIO, "stderr": "", "error": None}

    monkeypatch.setattr("mcp_server.server.execute", execute_falso)
    return comandos


@pytest.mark.anyio
async def test_server_speaks_revision_2026_07_28():
    async with Client(criar_servidor(), raise_exceptions=True) as client:
        assert client.protocol_version == "2026-07-28"


@pytest.mark.anyio
async def test_lists_tools_in_whitelist_order():
    async with Client(criar_servidor(), raise_exceptions=True) as client:
        resultado = await client.list_tools()

    assert [tool.name for tool in resultado.tools] == list(ALLOWED_COMMANDS)


@pytest.mark.anyio
async def test_tools_are_read_only():
    async with Client(criar_servidor(), raise_exceptions=True) as client:
        resultado = await client.list_tools()

    anotacoes = [tool.annotations for tool in resultado.tools]
    assert all(a is not None and a.read_only_hint for a in anotacoes)
    assert all(a is not None and not a.destructive_hint for a in anotacoes)


@pytest.mark.anyio
async def test_tool_without_parameter_runs_and_returns_the_summary(executados):
    async with Client(criar_servidor(), raise_exceptions=True) as client:
        resultado = await client.call_tool("espaco_disco", {})

    assert executados == ["df -h"]
    assert resultado.structured_content["executado"] is True
    assert "disco_acima_de_90%" in resultado.structured_content["alertas"]


class Responder:
    def __init__(self, content=None, action="accept"):
        self.content = content
        self.action = action
        self.perguntas: list[str] = []

    async def __call__(self, context, params):
        self.perguntas.append(params.message)
        return ElicitResult(action=self.action, content=self.content)


@pytest.mark.anyio
async def test_tool_with_parameter_exposes_only_the_parameter():
    async with Client(criar_servidor(), raise_exceptions=True) as client:
        resultado = await client.list_tools()

    ping = next(tool for tool in resultado.tools if tool.name == "ping")
    assert list(ping.input_schema["properties"]) == ["host"]
    assert ping.input_schema["required"] == ["host"]


@pytest.mark.anyio
async def test_dangerous_parameter_is_blocked_without_running(executados):
    pergunta = Responder({"executar": True})
    async with Client(
        criar_servidor(), raise_exceptions=True, elicitation_callback=pergunta
    ) as client:
        resultado = await client.call_tool("ping", {"host": "8.8.8.8; rm -rf /"})

    assert resultado.is_error
    mensagem = resultado.content[0]
    assert isinstance(mensagem, TextContent)
    assert "Comando bloqueado pela validação" in mensagem.text
    assert pergunta.perguntas == []
    assert executados == []


@pytest.mark.anyio
async def test_high_tool_asks_first_and_runs_when_approved(executados):
    pergunta = Responder({"executar": True})
    async with Client(
        criar_servidor(), raise_exceptions=True, elicitation_callback=pergunta
    ) as client:
        resultado = await client.call_tool("ping", {"host": "8.8.8.8"})

    assert pergunta.perguntas == ["Vou executar `ping -c 4 8.8.8.8`. Confirma?"]
    assert executados == ["ping -c 4 8.8.8.8"]
    assert resultado.structured_content["executado"] is True


@pytest.mark.anyio
async def test_denied_high_tool_does_not_run(executados):
    pergunta = Responder({"executar": False})
    async with Client(
        criar_servidor(), raise_exceptions=True, elicitation_callback=pergunta
    ) as client:
        resultado = await client.call_tool("ping", {"host": "8.8.8.8"})

    assert executados == []
    assert resultado.structured_content["executado"] is False
    assert resultado.structured_content["alertas"] == ["nao_confirmado"]


@pytest.mark.anyio
async def test_rejected_high_tool_does_not_run(executados):
    pergunta = Responder(action="decline")
    async with Client(
        criar_servidor(), raise_exceptions=True, elicitation_callback=pergunta
    ) as client:
        resultado = await client.call_tool("ping", {"host": "8.8.8.8"})

    assert resultado.is_error
    assert executados == []


@pytest.mark.anyio
async def test_client_without_elicitation_does_not_run_high_tool(executados):
    async with Client(criar_servidor(), raise_exceptions=True) as client:
        with pytest.raises(MCPError) as erro:
            await client.call_tool("ping", {"host": "8.8.8.8"})

    assert erro.value.code == -32021
    assert executados == []
