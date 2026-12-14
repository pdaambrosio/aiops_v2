import argparse
import inspect
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.mcpserver import Elicit, Resolve
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from config import ALLOWED_COMMANDS
from core import ValidationError, execute, mount_command, summarize_result

NETWORK_COMMANDS = {"ping", "curl_test"}

ToolFunction = Callable[..., Awaitable[Any]]


class Confirmation(BaseModel):
    executar: bool = Field(description="Executar este comando agora?")


class CommandResult(BaseModel):
    tool: str
    comando: str
    executado: bool
    sucesso: bool
    saida: str
    alertas: list[str]


def _build_command(name: str, arguments: dict[str, Any]) -> str:
    try:
        return mount_command(name, arguments)
    except ValidationError as error:
        raise ToolError(f"Comando bloqueado pela validação: {error}") from error


def _run_command(name: str, arguments: dict[str, Any]) -> CommandResult:
    command = _build_command(name, arguments)
    summary = summarize_result(execute(command, timeout=ALLOWED_COMMANDS[name].get("timeout")))
    return CommandResult(
        tool=name,
        comando=command,
        executado=True,
        sucesso=summary["success"],
        saida=summary["text"],
        alertas=summary["alerts"],
    )


def _declined(name: str, command: str) -> CommandResult:
    return CommandResult(
        tool=name,
        comando=command,
        executado=False,
        sucesso=False,
        saida="Execução não confirmada pelo usuário.",
        alertas=["nao_confirmado"],
    )


def _parameters(config: dict[str, Any]) -> list[inspect.Parameter]:
    parameter_name = config.get("requer_parametro")
    if not parameter_name:
        return []
    description = f"Valor de '{parameter_name}' para: {config['descricao']}"
    annotation = Annotated[str, Field(description=description)]
    return [
        inspect.Parameter(parameter_name, inspect.Parameter.KEYWORD_ONLY, annotation=annotation)
    ]


def _with_signature(
    function: ToolFunction, parameters: list[inspect.Parameter], return_type: Any
) -> ToolFunction:
    function.__dict__["__signature__"] = inspect.Signature(
        parameters, return_annotation=return_type
    )
    function.__annotations__ = {p.name: p.annotation for p in parameters} | {"return": return_type}
    return function


def _create_confirmer(name: str, parameters: list[inspect.Parameter]) -> ToolFunction:
    async def confirm(**arguments: str) -> Confirmation | Elicit[Confirmation]:
        command = _build_command(name, arguments)
        return Elicit(f"Vou executar `{command}`. Confirma?", Confirmation)

    return _with_signature(confirm, parameters, Confirmation | Elicit[Confirmation])


def _create_tool(name: str, config: dict[str, Any]) -> ToolFunction:
    parameters = _parameters(config)

    if config["seguranca"] != "alta":

        async def tool(**arguments: str) -> CommandResult:
            return _run_command(name, arguments)

        return _with_signature(tool, parameters, CommandResult)

    confirmation = inspect.Parameter(
        "confirmation",
        inspect.Parameter.KEYWORD_ONLY,
        annotation=Annotated[Confirmation, Resolve(_create_confirmer(name, parameters))],
    )

    async def confirmed_tool(confirmation: Confirmation, **arguments: str) -> CommandResult:
        if not confirmation.executar:
            return _declined(name, _build_command(name, arguments))
        return _run_command(name, arguments)

    return _with_signature(confirmed_tool, [*parameters, confirmation], CommandResult)


def create_server() -> MCPServer:
    server = MCPServer(
        "aiops-v2", instructions="Diagnóstico de servidor Linux por uma whitelist de comandos."
    )
    for name, config in ALLOWED_COMMANDS.items():
        server.add_tool(
            _create_tool(name, config),
            name=name,
            description=f"[{config['categoria']}] {config['descricao']}",
            annotations=ToolAnnotations(
                read_only_hint=True,
                destructive_hint=False,
                open_world_hint=name in NETWORK_COMMANDS,
            ),
        )
    return server


mcp = create_server()


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor MCP da whitelist do aiops_v2")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run("stdio")
    else:
        mcp.run("streamable-http", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
