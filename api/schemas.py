from typing import Any, Literal

from pydantic import BaseModel, Field

from agents.report import DiagnosisReport


class DiagnoseRequest(BaseModel):
    pergunta: str = Field(
        min_length=1, max_length=500, examples=["como estão a memória e o disco?"]
    )
    sessao_id: str | None = Field(default=None, max_length=64)


class ConfirmacaoRequest(BaseModel):
    aprovar: bool


class ComandoPendente(BaseModel):
    name: str
    comando: str
    seguranca: str
    args: dict[str, Any] = {}
    parametro_fora_da_pergunta: bool = False


class Passo(BaseModel):
    tool: str
    comando: str
    alertas: list[str] = []


class DiagnoseResponse(BaseModel):
    status: Literal["concluido", "aguardando_confirmacao"]
    sessao_id: str
    diagnostico_id: str | None = None
    pendentes: list[ComandoPendente] = []
    passos: list[Passo] = []
    relatorio: DiagnosisReport | None = None
    resposta: str | None = None
    erro: str | None = None
    avisos_de_seguranca: list[str] = []


class HealthResponse(BaseModel):
    status: Literal["ok", "indisponivel"]
    modelo: str
