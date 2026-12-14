import pytest
from mcp import Client, MCPError
from mcp.types import ElicitResult, TextContent

from config import ALLOWED_COMMANDS
from mcp_server.server import create_server

DF_FULL = "Filesystem Size Used Avail Use% Mounted on\n/dev/sda1 50G 48G 2G 96% /"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def executed(monkeypatch):
    commands = []

    def fake_execute(command, timeout=None):
        commands.append(command)
        return {"success": True, "returncode": 0, "stdout": DF_FULL, "stderr": "", "error": None}

    monkeypatch.setattr("mcp_server.server.execute", fake_execute)
    return commands


@pytest.mark.anyio
async def test_server_speaks_revision_2026_07_28():
    async with Client(create_server(), raise_exceptions=True) as client:
        assert client.protocol_version == "2026-07-28"


@pytest.mark.anyio
async def test_lists_tools_in_whitelist_order():
    async with Client(create_server(), raise_exceptions=True) as client:
        result = await client.list_tools()

    assert [tool.name for tool in result.tools] == list(ALLOWED_COMMANDS)


@pytest.mark.anyio
async def test_tools_are_read_only():
    async with Client(create_server(), raise_exceptions=True) as client:
        result = await client.list_tools()

    annotations = [tool.annotations for tool in result.tools]
    assert all(a is not None and a.read_only_hint for a in annotations)
    assert all(a is not None and not a.destructive_hint for a in annotations)


@pytest.mark.anyio
async def test_tool_without_parameter_runs_and_returns_the_summary(executed):
    async with Client(create_server(), raise_exceptions=True) as client:
        result = await client.call_tool("espaco_disco", {})

    assert executed == ["df -h"]
    assert result.structured_content["executado"] is True
    assert "disco_acima_de_90%" in result.structured_content["alertas"]


class Responder:
    def __init__(self, content=None, action="accept"):
        self.content = content
        self.action = action
        self.questions: list[str] = []

    async def __call__(self, context, params):
        self.questions.append(params.message)
        return ElicitResult(action=self.action, content=self.content)


@pytest.mark.anyio
async def test_tool_with_parameter_exposes_only_the_parameter():
    async with Client(create_server(), raise_exceptions=True) as client:
        result = await client.list_tools()

    ping = next(tool for tool in result.tools if tool.name == "ping")
    assert list(ping.input_schema["properties"]) == ["host"]
    assert ping.input_schema["required"] == ["host"]


@pytest.mark.anyio
async def test_dangerous_parameter_is_blocked_without_running(executed):
    responder = Responder({"executar": True})
    async with Client(
        create_server(), raise_exceptions=True, elicitation_callback=responder
    ) as client:
        result = await client.call_tool("ping", {"host": "8.8.8.8; rm -rf /"})

    assert result.is_error
    message = result.content[0]
    assert isinstance(message, TextContent)
    assert "Comando bloqueado pela validação" in message.text
    assert responder.questions == []
    assert executed == []


@pytest.mark.anyio
async def test_high_tool_asks_first_and_runs_when_approved(executed):
    responder = Responder({"executar": True})
    async with Client(
        create_server(), raise_exceptions=True, elicitation_callback=responder
    ) as client:
        result = await client.call_tool("ping", {"host": "8.8.8.8"})

    assert responder.questions == ["Vou executar `ping -c 4 8.8.8.8`. Confirma?"]
    assert executed == ["ping -c 4 8.8.8.8"]
    assert result.structured_content["executado"] is True


@pytest.mark.anyio
async def test_denied_high_tool_does_not_run(executed):
    responder = Responder({"executar": False})
    async with Client(
        create_server(), raise_exceptions=True, elicitation_callback=responder
    ) as client:
        result = await client.call_tool("ping", {"host": "8.8.8.8"})

    assert executed == []
    assert result.structured_content["executado"] is False
    assert result.structured_content["alertas"] == ["nao_confirmado"]


@pytest.mark.anyio
async def test_rejected_high_tool_does_not_run(executed):
    responder = Responder(action="decline")
    async with Client(
        create_server(), raise_exceptions=True, elicitation_callback=responder
    ) as client:
        result = await client.call_tool("ping", {"host": "8.8.8.8"})

    assert result.is_error
    assert executed == []


@pytest.mark.anyio
async def test_client_without_elicitation_does_not_run_high_tool(executed):
    async with Client(create_server(), raise_exceptions=True) as client:
        with pytest.raises(MCPError) as error:
            await client.call_tool("ping", {"host": "8.8.8.8"})

    assert error.value.code == -32021
    assert executed == []
