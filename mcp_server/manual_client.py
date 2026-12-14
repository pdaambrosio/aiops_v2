import json
import sys
from typing import Any

import anyio
from mcp import Client, StdioServerParameters
from mcp.client.session import ClientRequestContext
from mcp.types import ElicitRequestParams, ElicitResult, TextContent


async def ask_in_terminal(
    context: ClientRequestContext, params: ElicitRequestParams
) -> ElicitResult:
    answer = input(f"{params.message} [s/n] ").strip().lower()
    return ElicitResult(action="accept", content={"executar": answer in {"s", "sim"}})


async def main(tool: str, arguments: dict[str, Any]) -> None:
    server = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"])
    async with Client(server, elicitation_callback=ask_in_terminal) as client:
        print(f"Protocolo: {client.protocol_version}")
        result = await client.call_tool(tool, arguments)
        if result.is_error:
            message = result.content[0]
            text = message.text if isinstance(message, TextContent) else str(message)
            print(f"Erro: {text}")
            return
        print(json.dumps(result.structured_content, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    anyio.run(main, sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else {})
