import argparse
import logging
import sys
from collections import defaultdict
from collections.abc import Sequence
from unittest.mock import patch

from opentelemetry.sdk.trace import ReadableSpan

from agents.graph import AgentGraph
from config import OLLAMA_MODEL
from evals.cases import CASES
from evals.run_evals import SimulatedExecutor
from utils import in_memory_tracing

NODES = {
    "decide_tool",
    "validate",
    "confirm",
    "execute",
    "analyze",
    "decide_next",
    "retrieve_playbook",
    "finalize",
}


def print_spans(spans: Sequence[ReadableSpan]) -> None:
    start = min(span.start_time or 0 for span in spans)
    by_node: dict[str, float] = defaultdict(float)

    print(f"{'início':>8}  {'duração':>8}  {'tipo':<10}  observação")
    for span in sorted(spans, key=lambda s: s.start_time or 0):
        begin = span.start_time or 0
        duration = ((span.end_time or begin) - begin) / 1e6
        attributes = span.attributes or {}
        kind = str(attributes.get("openinference.span.kind", ""))
        output = str(attributes.get("output.value", ""))[:50].replace("\n", " ")
        print(f"{(begin - start) / 1e6:8.0f}  {duration:8.0f}  {kind:<10}  {span.name}  {output}")
        if span.name in NODES:
            by_node[span.name] += duration

    print(f"\nModelo: {OLLAMA_MODEL}")
    for node, ms in sorted(by_node.items(), key=lambda item: -item[1]):
        print(f"  {node:<18} {ms:8.0f} ms")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Mostra o trace de uma pergunta no terminal, sem o Phoenix"
    )
    parser.add_argument("case", metavar="caso", help="id de um caso de evals/cases.py")
    args = parser.parse_args()

    case = next((c for c in CASES if c["id"] == args.case), None)
    if case is None:
        print(f"Caso não encontrado. Disponíveis: {', '.join(c['id'] for c in CASES)}")
        return 2

    logging.disable(logging.WARNING)
    tracing, exporter = in_memory_tracing()
    with patch("agents.graph.execute", SimulatedExecutor(case["saidas"])):
        agent = AgentGraph(tracing=tracing, confirm_callback=lambda payload: "s")
        agent.diagnose(case["pergunta"])
    tracing.close()

    print_spans(exporter.get_finished_spans())
    return 0


if __name__ == "__main__":
    sys.exit(main())
