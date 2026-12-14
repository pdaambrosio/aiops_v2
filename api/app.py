from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Annotated, cast

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status

from agents.graph import MAX_CONVERSATION_TURNS, AgentGraph, DiagnosticResult
from api.schemas import (
    ComandoPendente,
    ConfirmacaoRequest,
    DiagnoseRequest,
    DiagnoseResponse,
    HealthResponse,
    Passo,
)
from api.sessions import SessionStore
from config import API_MAX_SESSIONS, APP_VERSION, OLLAMA_MODEL, validate_config


def create_app(agent_factory: Callable[[], AgentGraph] = AgentGraph) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.agent = agent_factory()
        app.state.sessions = SessionStore(
            max_sessions=API_MAX_SESSIONS, max_turns=MAX_CONVERSATION_TURNS
        )
        try:
            yield
        finally:
            app.state.agent.tracing.flush()

    app = FastAPI(title="aiops_v2", version=APP_VERSION, lifespan=lifespan)
    _register_routes(app)
    return app


def get_agent(request: Request) -> AgentGraph:
    return cast(AgentGraph, request.app.state.agent)


def get_sessions(request: Request) -> SessionStore:
    return cast(SessionStore, request.app.state.sessions)


AgentDep = Annotated[AgentGraph, Depends(get_agent)]
SessionsDep = Annotated[SessionStore, Depends(get_sessions)]


def _to_response(
    result: DiagnosticResult, session_id: str, sessions: SessionStore
) -> DiagnoseResponse:
    passos = [
        Passo(tool=s["tool"], comando=s["comando"], alertas=s.get("alertas") or [])
        for s in result.history
    ]

    if result.pending and result.thread_id is not None:
        sessions.remember_pending(result.thread_id, session_id)
        return DiagnoseResponse(
            status="aguardando_confirmacao",
            sessao_id=session_id,
            diagnostico_id=result.thread_id,
            pendentes=[ComandoPendente.model_validate(p) for p in result.pending],
            passos=passos,
        )

    sessions.add_turn(session_id, result.conversation_turn())
    return DiagnoseResponse(
        status="concluido",
        sessao_id=session_id,
        diagnostico_id=result.thread_id,
        passos=passos,
        relatorio=result.report,
        resposta=result.final_answer,
        erro=result.error,
        avisos_de_seguranca=result.security_warnings,
    )


def _register_routes(app: FastAPI) -> None:
    @app.get("/health", response_model=HealthResponse)
    def health(response: Response) -> HealthResponse:
        if validate_config():
            return HealthResponse(status="ok", modelo=OLLAMA_MODEL)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="indisponivel", modelo=OLLAMA_MODEL)

    @app.post("/diagnose", response_model=DiagnoseResponse)
    def diagnose(body: DiagnoseRequest, agent: AgentDep, sessions: SessionsDep) -> DiagnoseResponse:
        session_id = sessions.open(body.sessao_id)
        result = agent.start(body.pergunta, sessions.conversation(session_id), session_id)
        return _to_response(result, session_id, sessions)

    @app.post("/diagnose/{diagnostico_id}/confirmacao", response_model=DiagnoseResponse)
    def confirm(
        diagnostico_id: str, body: ConfirmacaoRequest, agent: AgentDep, sessions: SessionsDep
    ) -> DiagnoseResponse:
        session_id = sessions.take_pending(diagnostico_id)
        if session_id is None:
            raise HTTPException(
                status_code=404, detail="Diagnóstico não encontrado ou já confirmado."
            )
        try:
            result = agent.resume(diagnostico_id, "s" if body.aprovar else "n", session_id)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        return _to_response(result, session_id, sessions)


app = create_app()
