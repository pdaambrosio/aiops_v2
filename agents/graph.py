import contextvars
import operator
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict
from uuid import uuid4

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from agents.guard import flagged_parameter, untrusted_references
from agents.llm import get_llm
from agents.prompts import (
    SYSTEM_ANALYSIS_MULTI,
    SYSTEM_CHOICE,
    SYSTEM_DECIDE_NEXT,
    SYSTEM_FINALIZE,
    mount_end_human_choice,
    mount_human_analysis,
    mount_human_choice,
    mount_next_human_choice,
)
from agents.report import DiagnosisReport, render_report
from agents.tools import _format_to_llm, build_tools
from config import ALLOWED_COMMANDS, LLM_TOOL_TEMPERATURE, OLLAMA_MODEL
from core import ValidationError, execute, mount_command, summarize_result
from rag import search_playbook
from utils import Tracing, get_logger, get_tracing

logger = get_logger(__name__)

MAX_ITERATIONS = 3
MAX_LLM_RETRIES = 3
MAX_PARALLEL_COMMANDS = 4
MAX_CONVERSATION_TURNS = 5


class NextDecision(BaseModel):
    """Structured output node decide_next"""

    needs_more: bool = Field(description="Se é preciso rodar mais um comando.")
    reason: str = Field(description="Justificativa curta da decisão.")


class AgentState(TypedDict, total=False):
    """Shared state between graph nodes"""

    question: str
    iteration: int
    conversation: list[dict[str, Any]]
    playbook: str | None
    # history (accumulates across iterations)
    history: Annotated[list[dict[str, Any]], operator.add]
    executed: Annotated[list[str], operator.add]
    errors: Annotated[list[str], operator.add]
    analyses: Annotated[list[str], operator.add]  # one per iteration, not per tool
    # fan-out of the current iteration (overwritten each round)
    tools_pending: list[dict[str, Any]]
    checked: list[dict[str, Any]]
    summary: list[dict[str, Any]]
    # control
    should_proceed: bool
    final_answer: str
    report: DiagnosisReport | None
    security_warnings: list[str]


@dataclass
class DiagnosticResult:
    """Structured output node diagnostic result"""

    question: str
    history: list[dict[str, Any]] = field(default_factory=list)
    analyses: list[str] = field(default_factory=list)
    iteration: int = 0
    final_answer: str = ""
    report: DiagnosisReport | None = None
    error: str | None = None
    security_warnings: list[str] = field(default_factory=list)
    thread_id: str | None = None
    pending: list[dict[str, Any]] = field(default_factory=list)

    def conversation_turn(self) -> dict[str, Any]:
        answer = self.report.interpretacao if self.report else self.final_answer
        return {
            "pergunta": self.question,
            "resposta": answer,
            "avisos": list(self.security_warnings),
        }


class AgentGraph:
    """Diagnose agent graph"""

    def __init__(
        self,
        max_iterations: int = MAX_ITERATIONS,
        max_llm_retries: int = MAX_LLM_RETRIES,
        max_parallel: int = MAX_PARALLEL_COMMANDS,
        max_conversation_turns: int = MAX_CONVERSATION_TURNS,
        confirm_callback: Callable[[list[dict[str, Any]]], str] | None = None,
        tracing: Tracing | None = None,
    ) -> None:
        self.max_iterations = max_iterations
        self.max_llm_retries = max_llm_retries
        self.max_parallel = max_parallel
        self.max_conversation_turns = max_conversation_turns
        self.confirm_callback = confirm_callback or self._default_confirm_callback
        self.conversation: list[dict[str, Any]] = []
        self.tracing = tracing or get_tracing()
        self.session_id = str(uuid4())
        self.llm = get_llm()
        self.llm_decision = get_llm(LLM_TOOL_TEMPERATURE)
        self.tools = build_tools()
        self.llm_with_tools = self.llm_decision.bind_tools(self.tools)
        self.checkpointer = MemorySaver(
            serde=JsonPlusSerializer(allowed_msgpack_modules=[("agents.report", "DiagnosisReport")])
        )
        self.graph = self._build_graph()

    @staticmethod
    def _default_confirm_callback(pending: list[dict[str, Any]]) -> str:
        print("\nComandos que exigem confirmação antes de executar:")
        for c in pending:
            print(f"  - {c['name']} (seguranca={c['seguranca']}): $ {c['comando']}")
            if c.get("parametro_fora_da_pergunta"):
                print(
                    "    ATENÇÃO: o valor do parâmetro não aparece na sua pergunta. "
                    "Ele pode ter vindo da saída de um comando; confira antes de aprovar."
                )
        return input("Confirma a execução? [s/n] ").strip().lower()

    def _invoke_with_retry(self, runnable: Any, message: list[Any], label: str) -> Any | None:
        """Invoke the LLM retrying on transient backend failures"""
        for attempt in range(1, self.max_llm_retries + 1):
            try:
                result = runnable.invoke(message, stream=False)
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    f"{label}: falha do LLM (tentativa {attempt}/{self.max_llm_retries}): {e}"
                )
                continue

            if result is not None:
                return result

            logger.warning(
                f"{label}: o modelo respondeu sem preencher o schema "
                f"(tentativa {attempt}/{self.max_llm_retries})"
            )

        logger.error(f"{label}: LLM falhou em todas as tentativas.")
        return None

    # nodes
    def _n_decide_tool(self, state: AgentState) -> dict[str, Any]:
        """LLM choice the next tools (fan-out)"""
        executed = state.get("executed", [])
        message = [
            SystemMessage(content=SYSTEM_CHOICE),
            HumanMessage(
                content=mount_human_choice(
                    state["question"], executed, state.get("conversation", [])
                )
            ),
        ]

        response = self._invoke_with_retry(self.llm_with_tools, message, "decide_tool")
        if response is None:
            return {"tools_pending": [], "errors": ["O modelo de linguagem não respondeu."]}

        tool_calls = response.tool_calls or []
        pending: list[dict[str, Any]] = []
        seen = set(executed)

        for tool in tool_calls:
            name = tool["name"]
            if name in seen:
                continue
            seen.add(name)
            pending.append({"name": name, "args": tool.get("args", {}) or {}})

        if not pending:
            logger.info("decide_tool: nenhuma tool nova escolhida.")
            return {"tools_pending": []}

        logger.info(f"decide_tool: {len(pending)} tool(s) -> {[p['name'] for p in pending]}")

        return {"tools_pending": pending, "iteration": state.get("iteration", 0) + 1}

    def _n_validate(self, state: AgentState) -> dict[str, Any]:
        """security validation"""
        checked: list[dict[str, Any]] = []
        errors: list[str] = []

        for p in state.get("tools_pending", []):
            name, args = p["name"], p.get("args", {})

            if name not in ALLOWED_COMMANDS:
                errors.append(f"Tool '{name}' fora da whitelist.")
                continue

            suspicious = flagged_parameter(args, state.get("conversation", []), state["question"])
            if suspicious is not None:
                logger.warning(f"validate: bloqueado '{name}' - parâmetro suspeito {suspicious}")
                errors.append(
                    f"{name}: o parâmetro {suspicious} foi marcado como suspeito numa resposta "
                    "anterior e não foi executado"
                )
                continue

            try:
                command = mount_command(name, args)
            except ValidationError as e:
                logger.warning(f"validate: bloqueado '{name}' - {e}")
                errors.append(f"{name}: {e}")
                continue

            checked.append(
                {
                    "name": name,
                    "comando": command,
                    "seguranca": ALLOWED_COMMANDS[name]["seguranca"],
                    "args": args,
                }
            )
        return {"checked": checked, "errors": errors}

    @staticmethod
    def _parameter_outside_question(args: dict[str, Any], question: str) -> bool:
        question_lower = question.lower()
        return any(str(value).lower() not in question_lower for value in args.values())

    def _n_confirm(self, state: AgentState) -> dict[str, Any]:
        """human-in-the-loop: 'alta' needs confirmation"""
        checked = state.get("checked", [])
        auto = [c for c in checked if c["seguranca"] != "alta"]
        pending = [c for c in checked if c["seguranca"] == "alta"]

        if not pending:
            return {}

        payload = [
            {
                "name": c["name"],
                "comando": c["comando"],
                "seguranca": c["seguranca"],
                "args": c["args"],
                "parametro_fora_da_pergunta": self._parameter_outside_question(
                    c["args"], state["question"]
                ),
            }
            for c in pending
        ]
        suspicious_tools = [p["name"] for p in payload if p["parametro_fora_da_pergunta"]]
        if suspicious_tools:
            logger.warning(f"confirm: parâmetro que não aparece na pergunta em {suspicious_tools}")

        answer = interrupt(payload)
        confirmed = str(answer).strip().lower() in {"s", "sim", "y", "yes"}

        if confirmed:
            logger.info(f"confirm: usuário aprovou {[c['name'] for c in pending]}")
            return {"checked": auto + pending}

        logger.info(f"confirm: usuário recusou {[c['name'] for c in pending]}")
        return {
            "checked": auto,
            "errors": [f"{c['name']}: execução não confirmada pelo usuário." for c in pending],
        }

    def _execute_one(self, check: dict[str, Any]) -> dict[str, Any]:
        """Run a single validated command and summarize its output."""
        name, command = check["name"], check["comando"]
        cfg = ALLOWED_COMMANDS[name]
        with self.tracing.observation(name=f"tool:{name}", as_type="tool", input=command) as span:
            result = execute(command, timeout=cfg.get("timeout"))
            summary = summarize_result(result)
            span.update(
                output=summary["text"],
                metadata={"alertas": summary["alerts"], "success": summary["success"]},
                error=None if summary["success"] else "comando falhou",
            )
        summary["comando"] = command
        summary["tool"] = name
        return summary

    def _n_execute(self, state: AgentState) -> dict[str, Any]:
        """execute validated commands and summarize the outputs"""
        checked = state.get("checked", [])
        if not checked:
            return {"summary": []}

        if len(checked) == 1:
            return {"summary": [self._execute_one(checked[0])]}

        workers = min(len(checked), self.max_parallel)
        logger.info(f"execute: {len(checked)} comando(s) em {workers} thread(s)")
        contexts = [contextvars.copy_context() for _ in checked]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            summarized = list(
                pool.map(lambda ctx, check: ctx.run(self._execute_one, check), contexts, checked)
            )
        return {"summary": summarized}

    def _n_analyze(self, state: AgentState) -> dict[str, Any]:
        """the agent interprets the outputs of this round and logs the steps"""
        summaries = state.get("summary", [])
        if not summaries:
            return {}

        steps = [
            {
                "tool": s["tool"],
                "comando": s["comando"],
                "saida": s["text"],
                "alertas": s["alerts"],
            }
            for s in summaries
        ]
        names = [s["tool"] for s in summaries]

        message = [
            SystemMessage(content=SYSTEM_ANALYSIS_MULTI),
            HumanMessage(
                content=mount_human_analysis(
                    state["question"], [_format_to_llm(s) for s in summaries]
                )
            ),
        ]
        response = self._invoke_with_retry(self.llm, message, "analyze")
        if response is None:
            return {
                "history": steps,
                "executed": names,
                "errors": ["Não foi possível analisar as saídas (falha no modelo)."],
            }

        return {"history": steps, "executed": names, "analyses": [response.content]}

    def _n_decide_next(self, state: AgentState) -> dict[str, Any]:
        """agent decide if need run another command"""
        if state.get("iteration", 0) >= self.max_iterations:
            logger.info("decide_next: limite de iterações atingido")
            return {"should_proceed": False}
        message = [
            SystemMessage(content=SYSTEM_DECIDE_NEXT),
            HumanMessage(
                content=mount_next_human_choice(
                    state["question"], state["history"], state.get("analyses", [])
                )
            ),
        ]
        decision = self._invoke_with_retry(
            self.llm_decision.with_structured_output(NextDecision, method="function_calling"),
            message,
            "decide_next",
        )
        if decision is None:
            logger.warning("decide_next: sem decisão do modelo; finalizando.")
            return {"should_proceed": False}

        logger.info(f"decide_next: {decision.needs_more} ({decision.reason})")
        return {"should_proceed": bool(decision.needs_more)}

    def _n_retrieve_playbook(self, state: AgentState) -> dict[str, Any]:
        """rag: search a playbook when the investigation found alerts"""
        alerts = [a for step in state.get("history", []) for a in (step.get("alertas") or [])]
        if not alerts:
            logger.info("retrieve_playbook: nenhum alerta nas saídas; RAG não consultado")
            return {}

        query = f"{state['question']} {' '.join(alerts)}"

        with self.tracing.observation(
            name="rag:search_playbook", as_type="retriever", input=query
        ) as span:
            try:
                playbook = search_playbook(query)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"retrieve_playbook: busca falhou, seguindo sem o playbook: {e}")
                span.update(error=str(e))
                return {}
            span.update(output=playbook.splitlines()[0] if playbook else None)

        if playbook:
            logger.info("retrieve_playbook: playbook candidato injetado no prompt do finalize")
        return {"playbook": playbook} if playbook else {}

    def _n_finalize(self, state: AgentState) -> dict[str, Any]:
        """merge the history into the final response"""
        history = state.get("history", [])
        errors = state.get("errors", [])

        if not history:
            if errors:
                return {"final_answer": f"Não consegui investigar: {'; '.join(errors)}"}
            return {
                "final_answer": (
                    "Não consegui mapear sua pergunta para um comando de "
                    "diagnóstico conhecido. Tente reformular."
                )
            }
        analyses = state.get("analyses", [])
        message = [
            SystemMessage(content=SYSTEM_FINALIZE),
            HumanMessage(
                content=mount_end_human_choice(
                    state["question"],
                    history,
                    analyses,
                    state.get("conversation", []),
                    state.get("playbook"),
                )
            ),
        ]

        report = self._invoke_with_retry(
            self.llm.with_structured_output(DiagnosisReport, method="function_calling"),
            message,
            "finalize",
        )

        if report is None:
            response = (
                "Não consegui redigir a resposta final (falha no modelo), "
                "mas os comandos abaixo foram executados:\n"
                + "\n".join(f"  $ {s['comando']}" for s in history)
            )
            if analyses:
                response += "\n\n" + "\n".join(analyses)
        else:
            response = render_report(report)

        warnings: list[str] = []
        if report is not None:
            warnings = untrusted_references(
                f"{report.recomendacao} {report.proximo_passo}", history, state["question"]
            )
        if warnings:
            logger.warning(f"finalize: recomendação cita referências vindas das saídas: {warnings}")
            response = (
                f"{response}\n\n[ATENÇÃO: a recomendação cita {', '.join(warnings)}, "
                "que aparece só na saída de comandos e não na sua pergunta. "
                "Pode ser uma tentativa de manipulação: não execute sem conferir.]"
            )

        if errors:
            response = f"{response}\n\n[não foi possível executar: {'; '.join(errors)}]"
        return {"final_answer": response, "report": report, "security_warnings": warnings}

    # conditionals
    @staticmethod
    def _route_end_of_investigation(state: AgentState) -> str:
        return "retrieve_playbook" if state.get("history") else "finalize"

    def _route_after_decide_tool(self, state: AgentState) -> str:
        if state.get("tools_pending"):
            return "validate"
        return self._route_end_of_investigation(state)

    def _route_after_validate(self, state: AgentState) -> str:
        if state.get("checked"):
            return "execute"
        return self._route_end_of_investigation(state)

    def _route_after_confirm(self, state: AgentState) -> str:
        if state.get("checked"):
            return "execute"
        return self._route_end_of_investigation(state)

    def _route_after_decide_next(self, state: AgentState) -> str:
        if state.get("should_proceed") and state.get("iteration", 0) < self.max_iterations:
            return "decide_tool"
        return "retrieve_playbook"

    # build graph
    def _build_graph(self) -> CompiledStateGraph[AgentState, None, AgentState, AgentState]:
        b_graph = StateGraph(AgentState)
        b_graph.add_node("decide_tool", self._n_decide_tool)
        b_graph.add_node("validate", self._n_validate)
        b_graph.add_node("confirm", self._n_confirm)
        b_graph.add_node("execute", self._n_execute)
        b_graph.add_node("analyze", self._n_analyze)
        b_graph.add_node("retrieve_playbook", self._n_retrieve_playbook)
        b_graph.add_node("decide_next", self._n_decide_next)
        b_graph.add_node("finalize", self._n_finalize)

        b_graph.set_entry_point("decide_tool")
        b_graph.add_conditional_edges(
            "decide_tool",
            self._route_after_decide_tool,
            {
                "validate": "validate",
                "retrieve_playbook": "retrieve_playbook",
                "finalize": "finalize",
            },
        )
        b_graph.add_conditional_edges(
            "validate",
            self._route_after_validate,
            {
                "execute": "confirm",
                "retrieve_playbook": "retrieve_playbook",
                "finalize": "finalize",
            },
        )
        b_graph.add_conditional_edges(
            "confirm",
            self._route_after_confirm,
            {
                "execute": "execute",
                "retrieve_playbook": "retrieve_playbook",
                "finalize": "finalize",
            },
        )
        b_graph.add_edge("execute", "analyze")
        b_graph.add_edge("analyze", "decide_next")
        b_graph.add_conditional_edges(
            "decide_next",
            self._route_after_decide_next,
            {"decide_tool": "decide_tool", "retrieve_playbook": "retrieve_playbook"},
        )
        b_graph.add_edge("retrieve_playbook", "finalize")
        b_graph.add_edge("finalize", END)
        return b_graph.compile(checkpointer=self.checkpointer)

    def _config(self, thread_id: str, session_id: str | None = None) -> RunnableConfig:
        return {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": self.max_iterations * 7 + 5,
            "metadata": {"session_id": session_id or self.session_id},
        }

    def _run(
        self,
        graph_input: AgentState | Command[str],
        thread_id: str,
        trace_input: Any,
        session_id: str | None,
    ) -> DiagnosticResult:
        config = self._config(thread_id, session_id)
        with self.tracing.trace(
            name="diagnose",
            input=trace_input,
            session_id=config["metadata"]["session_id"],
            tags=[OLLAMA_MODEL],
            seed=thread_id,
        ) as root:
            result = self.graph.invoke(graph_input, config=config)
            diagnostic = self._to_result(thread_id, result)
            report = diagnostic.report
            root.update(
                output=report.model_dump() if report else diagnostic.final_answer,
                metadata={
                    "iteracoes": diagnostic.iteration,
                    "tools": [step["tool"] for step in diagnostic.history],
                    "pendentes": [c["name"] for c in diagnostic.pending],
                    "erros": diagnostic.error,
                    "avisos_de_seguranca": diagnostic.security_warnings,
                },
            )
        return diagnostic

    def start(
        self,
        question: str,
        conversation: list[dict[str, Any]] | None = None,
        session_id: str | None = None,
    ) -> DiagnosticResult:
        if conversation is None:
            conversation = self.conversation
        initial_state: AgentState = {
            "question": question,
            "iteration": 0,
            "conversation": conversation[-self.max_conversation_turns :],
            "history": [],
            "executed": [],
            "errors": [],
            "analyses": [],
        }
        return self._run(initial_state, str(uuid4()), question, session_id)

    def resume(
        self, thread_id: str, answer: str, session_id: str | None = None
    ) -> DiagnosticResult:
        if not self.graph.get_state(self._config(thread_id)).next:
            raise LookupError(f"Nenhum diagnóstico aguardando confirmação com id {thread_id}")
        return self._run(Command(resume=answer), thread_id, {"confirmacao": answer}, session_id)

    def _to_result(self, thread_id: str, result: dict[str, Any]) -> DiagnosticResult:
        if "__interrupt__" in result:
            return DiagnosticResult(
                question=result["question"],
                history=result.get("history", []),
                iteration=result.get("iteration", 0),
                thread_id=thread_id,
                pending=result["__interrupt__"][0].value,
            )

        errors = result.get("errors", [])
        return DiagnosticResult(
            question=result["question"],
            history=result.get("history", []),
            analyses=result.get("analyses", []),
            iteration=result.get("iteration", 0),
            final_answer=result.get("final_answer", ""),
            report=result.get("report"),
            error="; ".join(errors) if errors else None,
            thread_id=thread_id,
            security_warnings=result.get("security_warnings", []),
        )

    def diagnose(self, question: str) -> DiagnosticResult:
        result = self.start(question)
        while result.pending and result.thread_id is not None:
            answer = self.confirm_callback(result.pending)
            result = self.resume(result.thread_id, answer)

        self.conversation.append(result.conversation_turn())
        return result
