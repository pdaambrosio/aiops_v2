import os
from typing import Any

import chainlit as cl
import httpx

API_URL = os.getenv("AIOPS_API_URL", "http://127.0.0.1:8000")
API_TIMEOUT = httpx.Timeout(float(os.getenv("AIOPS_API_TIMEOUT", "300")))
CONFIRMATION_TIMEOUT = int(os.getenv("AIOPS_CONFIRMATION_TIMEOUT", "300"))

PARAMETER_WARNING = (
    "**ATENÇÃO:** o valor do parâmetro não aparece na sua pergunta. "
    "Ele pode ter vindo da saída de um comando; confira antes de aprovar."
)


async def _request(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    async with httpx.AsyncClient(base_url=API_URL, timeout=API_TIMEOUT) as client:
        response = await client.request(method, path, json=body)
        response.raise_for_status()
        data: dict[str, Any] = response.json()
        return data


def _describe_pending(pending: list[dict[str, Any]]) -> str:
    lines = ["Estes comandos exigem confirmação antes de executar:", ""]
    for command in pending:
        details = f"{command['name']}, segurança {command['seguranca']}"
        lines.append(f"- `{command['comando']}` ({details})")
        if command.get("parametro_fora_da_pergunta"):
            lines.append(f"  {PARAMETER_WARNING}")
    return "\n".join(lines)


async def _ask_confirmation(pending: list[dict[str, Any]]) -> bool:
    answer = await cl.AskActionMessage(
        content=_describe_pending(pending),
        actions=[
            cl.Action(name="aprovar", payload={"aprovar": True}, label="Aprovar"),
            cl.Action(name="recusar", payload={"aprovar": False}, label="Recusar"),
        ],
        timeout=CONFIRMATION_TIMEOUT,
    ).send()
    return bool(answer and answer["payload"].get("aprovar"))


async def _show_steps(steps: list[dict[str, Any]]) -> None:
    for step in steps:
        async with cl.Step(name=step["tool"], type="tool", show_input=False) as ui_step:
            alerts = step.get("alertas") or []
            ui_step.output = f"$ {step['comando']}\n" + (
                f"alertas: {', '.join(alerts)}" if alerts else "sem alertas"
            )


@cl.on_chat_start
async def on_chat_start() -> None:
    cl.user_session.set("session_id", None)
    try:
        health = await _request("GET", "/health")
    except httpx.HTTPError:
        await cl.Message(
            content=(
                f"A API do agente não respondeu em {API_URL}. "
                "Suba com `uv run python -m api` na raiz do projeto."
            )
        ).send()
        return

    if health.get("status") != "ok":
        await cl.Message(
            content="A API está no ar, mas o servidor de modelos não respondeu."
        ).send()
        return

    await cl.Message(
        content=(
            f"Pronto. Modelo: `{health.get('modelo')}`. "
            "Faça uma pergunta sobre o servidor, por exemplo: como estão a memória e o disco?"
        )
    ).send()


@cl.on_message
async def on_message(message: cl.Message) -> None:
    body: dict[str, Any] = {"pergunta": message.content}
    session_id = cl.user_session.get("session_id")
    if session_id:
        body["sessao_id"] = session_id

    try:
        data = await _request("POST", "/diagnose", body)
        cl.user_session.set("session_id", data["sessao_id"])
        while data["status"] == "aguardando_confirmacao":
            approved = await _ask_confirmation(data["pendentes"])
            data = await _request(
                "POST",
                f"/diagnose/{data['diagnostico_id']}/confirmacao",
                {"aprovar": approved},
            )
    except httpx.HTTPStatusError as error:
        await cl.Message(
            content=f"A API recusou o pedido ({error.response.status_code}): {error.response.text}"
        ).send()
        return
    except httpx.HTTPError as error:
        await cl.Message(content=f"Não consegui falar com a API em {API_URL}: {error}").send()
        return

    await _show_steps(data.get("passos") or [])
    await cl.Message(content=data.get("resposta") or "O agente não devolveu resposta.").send()
