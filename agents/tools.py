from collections.abc import Callable
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field, create_model

from agents.prompts import as_untrusted_data
from config import ALLOWED_COMMANDS
from core import execute, mount_command, summarize_result
from utils import get_logger

logger = get_logger(__name__)


def execute_tool_command(name: str, parameter: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute tool command"""
    command_config = ALLOWED_COMMANDS[name]
    command = mount_command(name, parameter)
    result = execute(command, timeout=command_config.get("timeout"))
    summarize = summarize_result(result)
    summarize["comando"] = command
    summarize["tool"] = name
    return summarize


def _format_to_llm(summarize: dict[str, Any]) -> str:
    """Format the tool text to LLM"""
    parts = [f"$ {summarize['comando']}", as_untrusted_data(summarize["text"])]
    if summarize["alerts"]:
        parts.append(f"[alertas detectados: {', '.join(summarize['alerts'])}]")

    return "\n".join(parts)


def _create_tool(name: str, config: dict[str, Any]) -> StructuredTool:
    """Create a structured tool to commands in the whitelist"""
    requires_parameters = config.get("requer_parametro")

    func: Callable[..., str]
    args_schema: type[BaseModel] | None
    if requires_parameters:
        field_definitions: dict[str, Any] = {
            requires_parameters: (
                str,
                Field(description=f"Valor de '{requires_parameters}' para: {config['descricao']}"),
            )
        }
        args_schema = create_model(f"{name}_args", **field_definitions)

        def _func_with_parameter(**kwargs: Any) -> str:
            return _format_to_llm(execute_tool_command(name, kwargs))

        func = _func_with_parameter
    else:
        args_schema = None

        def _func_without_parameter() -> str:
            return _format_to_llm(execute_tool_command(name, {}))

        func = _func_without_parameter

    description = f"{config['descricao']} (categoria: {config['categoria']})"

    return StructuredTool.from_function(
        func=func, name=name, description=description, args_schema=args_schema
    )


def build_tools() -> list[StructuredTool]:
    """Generate a tool list based on ALLOWED_COMMANDS"""
    tools = [_create_tool(name, config) for name, config in ALLOWED_COMMANDS.items()]
    logger.info(f"Geradas {len(tools)} tools dinâmicas da whitelist.")
    return tools


if __name__ == "__main__":
    # local tests

    ## without parameter
    print("\n WITHOUT PARAMETER")
    result_execute_tool_command = execute_tool_command("memoria_livre")
    test_without_create_tool = _create_tool("memoria_livre", ALLOWED_COMMANDS["memoria_livre"])
    # print(json.dumps(result_execute_tool_command, indent=2, ensure_ascii=False))
    # print(_format_to_llm(result_execute_tool_command))
    print(test_without_create_tool.name)
    print(test_without_create_tool.description)
    print(test_without_create_tool.args)
    print(test_without_create_tool.args_schema)

    ## with parameter
    print("\n WITH PARAMETER")
    parameter_result_execute_tool_command = execute_tool_command(
        "curl_test", {"url": "https://www.google.com"}
    )
    test_with_create_tool = _create_tool("curl_test", ALLOWED_COMMANDS["curl_test"])
    # print(json.dumps(parameter_result_execute_tool_command, indent=2, ensure_ascii=False))
    # print(_format_to_llm(parameter_result_execute_tool_command))
    print(test_with_create_tool.name)
    print(test_with_create_tool.description)
    print(test_with_create_tool.args)
    print(test_with_create_tool.args_schema)

    ## with error
    print("\n WITH ERROR")
    error_execute_tool_command = execute_tool_command("status_nginx")
    test_error_create_tool = _create_tool("status_nginx", ALLOWED_COMMANDS["status_nginx"])
    # print(_format_to_llm(error_execute_tool_command))
    print(test_error_create_tool.name)
    print(test_error_create_tool.description)
    print(test_error_create_tool.args)
    print(test_error_create_tool.args_schema)
