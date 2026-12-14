import json
import sys
from typing import Any

import anyio
from mcp import Client, StdioServerParameters
from mcp.client.session import ClientRequestContext
from mcp.types import ElicitRequestParams, ElicitResult, TextContent


async def perguntar_no_terminal(
    context: ClientRequestContext, params: ElicitRequestParams
) -> ElicitResult:
    resposta = input(f"{params.message} [s/n] ").strip().lower()
    return ElicitResult(action="accept", content={"executar": resposta in {"s", "sim"}})


async def main(tool: str, argumentos: dict[str, Any]) -> None:
    servidor = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"])
    async with Client(servidor, elicitation_callback=perguntar_no_terminal) as client:
        print(f"Protocolo: {client.protocol_version}")
        resultado = await client.call_tool(tool, argumentos)
        if resultado.is_error:
            mensagem = resultado.content[0]
            texto = mensagem.text if isinstance(mensagem, TextContent) else str(mensagem)
            print(f"Erro: {texto}")
            return
        print(json.dumps(resultado.structured_content, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    anyio.run(main, sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else {})
