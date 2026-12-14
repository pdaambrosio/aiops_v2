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

COMANDOS_DE_REDE = {"ping", "curl_test"}

Ferramenta = Callable[..., Awaitable[Any]]


class Confirmacao(BaseModel):
    executar: bool = Field(description="Executar este comando agora?")


class ResultadoComando(BaseModel):
    tool: str
    comando: str
    executado: bool
    sucesso: bool
    saida: str
    alertas: list[str]


def _montar(nome: str, argumentos: dict[str, Any]) -> str:
    try:
        return mount_command(nome, argumentos)
    except ValidationError as erro:
        raise ToolError(f"Comando bloqueado pela validação: {erro}") from erro


def _executar(nome: str, argumentos: dict[str, Any]) -> ResultadoComando:
    comando = _montar(nome, argumentos)
    resumo = summarize_result(execute(comando, timeout=ALLOWED_COMMANDS[nome].get("timeout")))
    return ResultadoComando(
        tool=nome,
        comando=comando,
        executado=True,
        sucesso=resumo["success"],
        saida=resumo["text"],
        alertas=resumo["alerts"],
    )


def _recusado(nome: str, comando: str) -> ResultadoComando:
    return ResultadoComando(
        tool=nome,
        comando=comando,
        executado=False,
        sucesso=False,
        saida="Execução não confirmada pelo usuário.",
        alertas=["nao_confirmado"],
    )


def _parametros(config: dict[str, Any]) -> list[inspect.Parameter]:
    nome_parametro = config.get("requer_parametro")
    if not nome_parametro:
        return []
    descricao = f"Valor de '{nome_parametro}' para: {config['descricao']}"
    tipo = Annotated[str, Field(description=descricao)]
    return [inspect.Parameter(nome_parametro, inspect.Parameter.KEYWORD_ONLY, annotation=tipo)]


def _com_assinatura(
    funcao: Ferramenta, parametros: list[inspect.Parameter], retorno: Any
) -> Ferramenta:
    funcao.__dict__["__signature__"] = inspect.Signature(parametros, return_annotation=retorno)
    funcao.__annotations__ = {p.name: p.annotation for p in parametros} | {"return": retorno}
    return funcao


def _criar_confirmador(nome: str, parametros: list[inspect.Parameter]) -> Ferramenta:
    async def confirmar(**argumentos: str) -> Confirmacao | Elicit[Confirmacao]:
        comando = _montar(nome, argumentos)
        return Elicit(f"Vou executar `{comando}`. Confirma?", Confirmacao)

    return _com_assinatura(confirmar, parametros, Confirmacao | Elicit[Confirmacao])


def _criar_tool(nome: str, config: dict[str, Any]) -> Ferramenta:
    parametros = _parametros(config)

    if config["seguranca"] != "alta":

        async def tool(**argumentos: str) -> ResultadoComando:
            return _executar(nome, argumentos)

        return _com_assinatura(tool, parametros, ResultadoComando)

    confirmacao = inspect.Parameter(
        "confirmacao",
        inspect.Parameter.KEYWORD_ONLY,
        annotation=Annotated[Confirmacao, Resolve(_criar_confirmador(nome, parametros))],
    )

    async def tool_confirmada(confirmacao: Confirmacao, **argumentos: str) -> ResultadoComando:
        if not confirmacao.executar:
            return _recusado(nome, _montar(nome, argumentos))
        return _executar(nome, argumentos)

    return _com_assinatura(tool_confirmada, [*parametros, confirmacao], ResultadoComando)


def criar_servidor() -> MCPServer:
    servidor = MCPServer(
        "aiops-v2", instructions="Diagnóstico de servidor Linux por uma whitelist de comandos."
    )
    for nome, config in ALLOWED_COMMANDS.items():
        servidor.add_tool(
            _criar_tool(nome, config),
            name=nome,
            description=f"[{config['categoria']}] {config['descricao']}",
            annotations=ToolAnnotations(
                read_only_hint=True,
                destructive_hint=False,
                open_world_hint=nome in COMANDOS_DE_REDE,
            ),
        )
    return servidor


mcp = criar_servidor()


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor MCP da whitelist do aiops_v2")
    parser.add_argument("--transporte", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--porta", type=int, default=8001)
    args = parser.parse_args()

    if args.transporte == "stdio":
        mcp.run("stdio")
    else:
        mcp.run("streamable-http", host="127.0.0.1", port=args.porta)


if __name__ == "__main__":
    main()
