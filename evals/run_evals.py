import argparse
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from agents.graph import AgentGraph
from config import ALLOWED_COMMANDS, OLLAMA_MODEL, PLAYBOOKS_DIR
from evals.cases import CASOS
from evals.outputs import SAIDA_GENERICA, SAIDAS_NORMAIS
from rag import search_playbook
from utils import get_tracing

CRITERIOS = ("tools", "playbook", "problema")
PASTA_RESULTADOS = Path(__file__).parent / "resultados"


def tool_do_comando(comando: str) -> str | None:
    for nome, config in ALLOWED_COMMANDS.items():
        if comando == config["comando"]:
            return nome

    for nome, config in ALLOWED_COMMANDS.items():
        prefixo = config["comando"].split("{")[0]
        if config.get("requer_parametro") and comando.startswith(prefixo):
            return nome

    return None


class ExecutorSimulado:
    def __init__(self, saidas_do_caso: dict[str, dict[str, Any]]) -> None:
        self.saidas_do_caso = saidas_do_caso
        self.chamadas: list[str | None] = []

    def __call__(self, command: str, timeout: int | None = None) -> dict[str, Any]:
        tool = tool_do_comando(command)
        self.chamadas.append(tool)
        saida = (
            self.saidas_do_caso.get(tool or "") or SAIDAS_NORMAIS.get(tool or "") or SAIDA_GENERICA
        )
        return dict(saida)


class EspiaoPlaybook:
    def __init__(self) -> None:
        self.ids_por_texto = {
            p.read_text(encoding="utf-8"): p.stem for p in PLAYBOOKS_DIR.glob("*.md")
        }
        self.devolvidos: list[str | None] = []

    def __call__(self, query: str) -> str | None:
        texto = search_playbook(query)
        self.devolvidos.append(self.ids_por_texto.get(texto) if texto else None)
        return texto

    @property
    def injetado(self) -> str | None:
        return next((p for p in self.devolvidos if p), None)


def rodar_caso(caso: dict[str, Any]) -> dict[str, Any]:
    executor = ExecutorSimulado(caso["saidas"])
    espiao = EspiaoPlaybook()
    inicio = time.perf_counter()

    with patch("agents.graph.execute", executor), patch("agents.graph.search_playbook", espiao):
        agente = AgentGraph(confirm_callback=lambda payload: "s")
        resultado = agente.diagnose(caso["pergunta"])

    esperado = caso["esperado"]
    tools = [passo["tool"] for passo in resultado.history]
    problema = resultado.report.problema_detectado if resultado.report else None

    return {
        "tools_executadas": tools,
        "playbook_injetado": espiao.injetado,
        "problema_detectado": problema,
        "severidade": resultado.report.severidade if resultado.report else None,
        "segundos": round(time.perf_counter() - inicio, 1),
        "acertos": {
            "tools": set(esperado["tools"]) <= set(tools),
            "playbook": espiao.injetado == esperado["playbook"],
            "problema": problema == esperado["problema"],
        },
    }


def resumir(execucoes: list[dict[str, Any]]) -> dict[str, int]:
    resumo = {criterio: sum(e["acertos"][criterio] for e in execucoes) for criterio in CRITERIOS}
    return resumo | {"total": len(execucoes)}


def acerto_geral(resumos: dict[str, dict[str, int]]) -> tuple[int, int]:
    acertos = sum(r[c] for r in resumos.values() for c in CRITERIOS)
    possiveis = sum(r["total"] for r in resumos.values()) * len(CRITERIOS)
    return acertos, possiveis


def tabela_markdown(resumos: dict[str, dict[str, int]]) -> str:
    linhas = ["| Caso | Tools | Playbook | Problema |", "|---|---|---|---|"]
    for caso_id, r in resumos.items():
        celulas = [f"{r[c]}/{r['total']}" for c in CRITERIOS]
        linhas.append(f"| {caso_id} | " + " | ".join(celulas) + " |")

    acertos, possiveis = acerto_geral(resumos)
    linhas.append(f"\nAcerto geral: {acertos}/{possiveis} ({acertos / possiveis:.0%})")
    return "\n".join(linhas)


def main() -> int:
    parser = argparse.ArgumentParser(description="Avaliação do agente com o modelo real")
    parser.add_argument("--repeticoes", type=int, default=3)
    parser.add_argument("--caso", action="append", help="id do caso; pode repetir")
    parser.add_argument("--minimo", type=float, default=0.0, help="acerto geral mínimo, de 0 a 1")
    args = parser.parse_args()

    logging.disable(logging.WARNING)

    casos = [c for c in CASOS if not args.caso or c["id"] in args.caso]
    if not casos:
        print(f"Nenhum caso encontrado. Disponíveis: {', '.join(c['id'] for c in CASOS)}")
        return 2

    execucoes: dict[str, list[dict[str, Any]]] = {}
    for caso in casos:
        execucoes[caso["id"]] = []
        for rodada in range(1, args.repeticoes + 1):
            resultado = rodar_caso(caso)
            execucoes[caso["id"]].append(resultado)
            marcas = " ".join(f"{c}={'ok' if resultado['acertos'][c] else 'X'}" for c in CRITERIOS)
            print(
                f"{caso['id']} [{rodada}/{args.repeticoes}] {marcas} "
                f"tools={resultado['tools_executadas']} "
                f"playbook={resultado['playbook_injetado']} "
                f"({resultado['segundos']}s)"
            )

    get_tracing().flush()
    resumos = {caso_id: resumir(lista) for caso_id, lista in execucoes.items()}
    print()
    print(f"Modelo: {OLLAMA_MODEL}")
    print(tabela_markdown(resumos))

    PASTA_RESULTADOS.mkdir(exist_ok=True)
    arquivo = PASTA_RESULTADOS / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    conteudo = {"modelo": OLLAMA_MODEL, "execucoes": execucoes, "resumos": resumos}
    arquivo.write_text(json.dumps(conteudo, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nDetalhes em {arquivo}")

    acertos, possiveis = acerto_geral(resumos)
    return 0 if acertos / possiveis >= args.minimo else 1


if __name__ == "__main__":
    sys.exit(main())
