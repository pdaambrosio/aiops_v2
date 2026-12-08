import argparse
import logging
import sys
from collections import defaultdict
from collections.abc import Sequence
from unittest.mock import patch
from uuid import uuid4

from langfuse import Langfuse
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agents.graph import AgentGraph
from config import OLLAMA_MODEL
from evals.cases import CASOS
from evals.run_evals import ExecutorSimulado
from utils import Tracing

NOS = {
    "decide_tool",
    "validate",
    "confirm",
    "execute",
    "analyze",
    "decide_next",
    "retrieve_playbook",
    "finalize",
}


def tracing_em_memoria() -> tuple[Tracing, InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    public_key = f"pk-local-{uuid4()}"
    client = Langfuse(
        public_key=public_key,
        secret_key="sk-local",
        base_url="http://127.0.0.1:9",
        span_exporter=exporter,
        tracer_provider=TracerProvider(),
    )
    return Tracing(client, public_key), exporter


def imprimir(spans: Sequence[ReadableSpan]) -> None:
    inicio = min(span.start_time or 0 for span in spans)
    por_no: dict[str, float] = defaultdict(float)

    print(f"{'início':>8}  {'duração':>8}  {'tipo':<10}  observação")
    for span in sorted(spans, key=lambda s: s.start_time or 0):
        comeco = span.start_time or 0
        duracao = ((span.end_time or comeco) - comeco) / 1e6
        atributos = span.attributes or {}
        tipo = str(atributos.get("langfuse.observation.type", ""))
        saida = str(atributos.get("langfuse.observation.output", ""))[:50].replace("\n", " ")
        print(f"{(comeco - inicio) / 1e6:8.0f}  {duracao:8.0f}  {tipo:<10}  {span.name}  {saida}")
        if span.name in NOS:
            por_no[span.name] += duracao

    print(f"\nModelo: {OLLAMA_MODEL}")
    for no, ms in sorted(por_no.items(), key=lambda item: -item[1]):
        print(f"  {no:<18} {ms:8.0f} ms")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Mostra o trace de uma pergunta no terminal, sem Langfuse"
    )
    parser.add_argument("caso", help="id de um caso de evals/cases.py")
    args = parser.parse_args()

    caso = next((c for c in CASOS if c["id"] == args.caso), None)
    if caso is None:
        print(f"Caso não encontrado. Disponíveis: {', '.join(c['id'] for c in CASOS)}")
        return 2

    logging.disable(logging.WARNING)
    tracing, exporter = tracing_em_memoria()
    with patch("agents.graph.execute", ExecutorSimulado(caso["saidas"])):
        agente = AgentGraph(tracing=tracing, confirm_callback=lambda payload: "s")
        agente.diagnose(caso["pergunta"])
    tracing.flush()

    imprimir(exporter.get_finished_spans())
    return 0


if __name__ == "__main__":
    sys.exit(main())
