# aiops_v2

Agente de diagnóstico de infraestrutura Linux que roda 100% local. Recebe uma
pergunta em português, escolhe e executa comandos de uma whitelist de
diagnóstico e devolve um relatório com interpretação, severidade e
recomendação.

---

## Requisitos

| Item | Versão / observação |
|---|---|
| Sistema operacional | Linux |
| Python | 3.13 ou superior |
| [uv](https://docs.astral.sh/uv/) | gerenciador de dependências e ambiente |
| Docker Model Runner | serve os modelos localmente (porta `12434`) |
| Modelo de linguagem | `ai/qwen2.5` (precisa suportar tool calling) |
| Modelo de embedding | `ai/embeddinggemma` |

### Dependências Python

Definidas no `pyproject.toml`:

| Pacote | Versão mínima |
|---|---|
| `langchain-core` | 1.4.8 |
| `langchain-ollama` | 1.1.0 |
| `langgraph` | 1.2.10 |
| `pydantic` | 2.13.4 |
| `chromadb` | 1.5.9 |
| `requests` | 2.34.2 |
| `fastapi` | 0.165.2 |
| `uvicorn` | 0.54.0 |
| `arize-phoenix-otel` | 0.17.3 |
| `openinference-instrumentation-langchain` | 0.1.91 |
| `opentelemetry-sdk` | 1.46.1 |
| `mcp` | 2.3.0 |

Ferramentas de desenvolvimento (grupo `dev`): `pytest`, `pytest-cov`, `httpx2`, `ruff` e `mypy`.

---

## Instalação

```bash
git clone https://github.com/pdaambrosio/aiops_v2.git
cd aiops_v2

uv sync

docker model pull ai/qwen2.5
docker model pull ai/embeddinggemma
```

Confirme que o servidor de modelos responde:

```bash
curl -s http://localhost:12434/api/tags
```

---

## Docker Compose

O `compose.yaml` sobe a API, a interface web e o Phoenix com um comando só. Os
modelos continuam no Docker Model Runner da máquina (porta `12434`), com os
mesmos `docker model pull` da instalação.

```bash
docker compose up -d --build
```

| Serviço | Endereço | O que é |
|---|---|---|
| `ui` | http://localhost:8090 | interface de chat (Chainlit) |
| `api` | http://localhost:8000 | API HTTP do agente (`/docs` para a documentação interativa) |
| `phoenix` | http://localhost:6006 | traces de cada pergunta |

Tudo escuta só em `127.0.0.1`. As três imagens são construídas aqui, sobre a
imagem oficial `python:3.13-slim`; nenhuma imagem de terceiros sem selo de
oficial ou de publicador verificado no Docker Hub é usada. O Phoenix é
instalado pelo PyPI (`arize-phoenix` 22.2.0, travado no `phoenix/uv.lock`), e o
`uv`, pelo `pip`.

Para acompanhar e parar:

```bash
docker compose logs -f api
docker compose down          # para os containers; os traces e o índice dos playbooks ficam nos volumes
docker compose down -v       # para e apaga também os volumes
```

As variáveis `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_EMBEDDINGS_MODEL`,
`TRACING_ENABLED` e `LOG_LEVEL` podem ser trocadas no ambiente ou num arquivo
`.env` ao lado do `compose.yaml`.

**O que o agente enxerga dentro do container.** Os comandos de diagnóstico
rodam no container da API, e não diretamente na sua máquina. Para que o
diagnóstico faça sentido, o serviço `api` usa a rede e os processos do host
(`network_mode: host` e `pid: host`) e monta o `/var/log` do host só para
leitura:

| Enxerga o host | Enxerga só o container |
|---|---|
| `ps`, `uptime`, `free`, `ss`, `netstat`, `ping`, `curl`, `uname`, os arquivos de `/var/log` | `systemctl`, `journalctl`, `docker`, `apt list`, `df` e `du` (fora de `/var/log`) |

Os comandos da segunda coluna voltam com erro ou mostram os dados do
container. Para diagnosticar a máquina por completo, rode o agente direto no
host (`uv run python main.py` ou `uv run python -m api`). O `network_mode:
host` funciona no Docker Engine do Linux.

---

## Uso

```bash
uv run python main.py
```

O agente exibe as configurações ativas, valida a conexão com o modelo e abre
um prompt interativo:

```
aiops_v2> como está o uso de disco do servidor?

Passo 1: espaco_disco -> df -h

[OK] O disco principal está com 21% de uso e as demais partições estão
dentro do normal.
Próximo passo: Nenhum.
```

Exemplos de perguntas:

- `faça uma avaliação geral de cpu, memória e disco`
- `quais processos estão consumindo mais memória?`
- `o nginx está rodando?`
- `o site https://exemplo.com está respondendo?`

Comandos que recebem parâmetro (`ping`, `curl_test`, `docker_logs`) pedem
confirmação antes de executar:

```
Comandos que exigem confirmação antes de executar:
  - curl_test (seguranca=alta): $ curl -I -s -m 5 'https://exemplo.com' | head -5
Confirma a execução? [s/n]
```

Se o valor do parâmetro não aparece na sua pergunta (por exemplo, um IP que
veio da saída de outro comando), a confirmação mostra um aviso `ATENÇÃO` antes
de pedir a resposta.

Para encerrar: `sair`, `exit`, `quit`, `q` ou `Ctrl+D`.

---

## API HTTP

O mesmo agente também pode ser usado por HTTP:

```bash
uv run python -m api
```

A API sobe em `http://127.0.0.1:8000`, e a documentação interativa fica em
`http://127.0.0.1:8000/docs`.

| Método | Rota | Descrição |
|---|---|---|
| `GET` | `/health` | `200` se o servidor de modelos responde, `503` se não |
| `POST` | `/diagnose` | recebe `{"pergunta": "...", "sessao_id": "..."}` e devolve o relatório ou os comandos que aguardam confirmação |
| `POST` | `/diagnose/{diagnostico_id}/confirmacao` | recebe `{"aprovar": true}` ou `{"aprovar": false}` e conclui o diagnóstico |

Comandos que pedem confirmação no terminal (`ping`, `curl_test`, `docker_logs`)
fazem a resposta voltar com `"status": "aguardando_confirmacao"`, a lista de
`pendentes` e um `diagnostico_id`:

```bash
curl -s -X POST http://127.0.0.1:8000/diagnose \
  -H 'Content-Type: application/json' \
  -d '{"pergunta": "o ip 8.8.8.8 está respondendo?"}'

curl -s -X POST http://127.0.0.1:8000/diagnose/<diagnostico_id>/confirmacao \
  -H 'Content-Type: application/json' \
  -d '{"aprovar": true}'
```

Envie o `sessao_id` devolvido nas perguntas seguintes para manter o contexto
da conversa. As sessões ficam em memória e se perdem quando o servidor
reinicia. A API não tem autenticação e escuta só em `127.0.0.1` por padrão.

---

## Interface web (Chainlit)

Uma interface de chat no navegador, feita com [Chainlit](https://chainlit.io),
que conversa com a API HTTP acima. Ela fica num projeto à parte, em `ui/`, com
o próprio ambiente: o Chainlit depende do SDK `mcp` 1.x, e o servidor MCP do
agente usa o 2.x, então os dois não cabem no mesmo ambiente.

Com a API no ar (`uv run python -m api`), em outro terminal:

```bash
cd ui
uv sync
uv run chainlit run app.py --port 8090
```

A interface abre em `http://localhost:8090`. O `--port` é necessário porque o
Chainlit usa a 8000 por padrão, a mesma da API.

Cada aba do navegador é uma sessão, com memória de conversa própria. Os
comandos que exigem confirmação aparecem com os botões **Aprovar** e
**Recusar** (e o aviso de ATENÇÃO quando o parâmetro não veio da pergunta); os
comandos executados aparecem como passos antes da resposta.

| Variável | Padrão | Descrição |
|---|---|---|
| `AIOPS_API_URL` | `http://127.0.0.1:8000` | endereço da API do agente |
| `AIOPS_API_TIMEOUT` | `300` | tempo máximo de uma resposta da API (segundos) |
| `AIOPS_CONFIRMATION_TIMEOUT` | `300` | tempo para aprovar ou recusar; sem resposta, o comando é recusado |

---

## Servidor MCP

Os comandos da whitelist também ficam disponíveis como tools de um servidor
[MCP](https://modelcontextprotocol.io), para qualquer cliente compatível
(Claude Code, Claude Desktop, IDEs). O servidor não usa o modelo local: só
valida, executa e devolve a saída resumida de cada comando, com os alertas.

```bash
# stdio (padrão): o cliente inicia o servidor como subprocesso
uv run python -m mcp_server.server

# Streamable HTTP em http://127.0.0.1:8001/mcp
uv run python -m mcp_server.server --transport streamable-http
```

Para registrar no Claude Code, use o caminho absoluto do projeto:

```bash
claude mcp add aiops-v2 -- uv run --directory /caminho/do/aiops_v2 python -m mcp_server.server
```

Os comandos que recebem parâmetro (`ping`, `curl_test`, `docker_logs`) pedem
confirmação ao usuário pelo cliente ("Vou executar `ping -c 4 8.8.8.8`.
Confirma?"). Se o cliente não souber fazer essa pergunta, esses três comandos
não rodam. O HTTP escuta só em `127.0.0.1` e não tem autenticação; para uso
local, prefira o stdio.

Para testar sem um cliente MCP, o cliente manual inicia o servidor e pergunta
a confirmação no terminal:

```bash
uv run python -m mcp_server.manual_client uptime
uv run python -m mcp_server.manual_client ping '{"host": "8.8.8.8"}'
```

---

## Tracing

Cada pergunta pode ser registrada no [Phoenix](https://github.com/Arize-ai/phoenix)
como um trace: os nós do grafo, as chamadas ao modelo, os comandos executados e
a busca de playbook, com entradas, saídas e tempos. O tracing é opcional e vem
desligado.

Suba o Phoenix localmente (um container só, com os dados em SQLite), pelo
serviço `phoenix` do `compose.yaml`:

```bash
docker compose up -d phoenix
```

E rode o agente com o tracing ligado:

```bash
TRACING_ENABLED=true uv run python main.py
```

Os traces aparecem em `http://localhost:6006`, no projeto `aiops-v2`. As
perguntas de uma mesma sessão (do terminal ou da API) ficam agrupadas, e a
pausa de confirmação continua no mesmo trace. Se o Phoenix estiver fora do ar,
o agente responde normalmente e só registra avisos de exportação no log.

A partir da versão 22, o Phoenix sobe com autenticação ligada por padrão. Para
mantê-la, retire o `PHOENIX_ENABLE_AUTH=false`, crie uma chave de API na
interface e exporte-a em `PHOENIX_API_KEY`.

Sem servidor, o mesmo trace pode ser visto no terminal para um caso de
`evals/cases.py`, com saídas simuladas dos comandos:

```bash
uv run python -m evals.trace_local disco_cheio
```

---

## Configuração

As opções podem ser sobrescritas por variáveis de ambiente.

| Variável | Padrão | Descrição |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:12434` | endereço do servidor de modelos |
| `OLLAMA_MODEL` | `docker.io/ai/qwen2.5:latest` | modelo de linguagem |
| `OLLAMA_EMBEDDINGS_MODEL` | `docker.io/ai/embeddinggemma:latest` | modelo de embedding |
| `LLM_TEMPERATURE` | `0.3` | temperatura da análise |
| `LLM_TOOL_TEMPERATURE` | `0.0` | temperatura da escolha de comandos |
| `OLLAMA_NUM_CTX` | `8192` | janela de contexto (tokens) |
| `OLLAMA_NUM_GPU` | `8` | camadas enviadas para a GPU |
| `PLAYBOOK_TOP_K` | `1` | quantidade de playbooks recuperados |
| `PLAYBOOK_MAX_DISTANCE` | `0.82` | distância máxima para um playbook ser usado |
| `COMMAND_TIMEOUT` | `30` | timeout padrão dos comandos (segundos) |
| `MAX_OUTPUT_LENGTH` | `5000` | tamanho máximo da saída enviada ao modelo |
| `MAX_ERROR_LENGTH` | `1000` | tamanho máximo do erro enviado ao modelo |
| `LOG_LEVEL` | `INFO` | nível de log |
| `DEBUG` | `false` | modo de depuração |
| `API_HOST` | `127.0.0.1` | endereço da API HTTP |
| `API_PORT` | `8000` | porta da API HTTP |
| `API_MAX_SESSIONS` | `100` | sessões de conversa mantidas em memória pela API |
| `TRACING_ENABLED` | `false` | envia os traces para o Phoenix |
| `PHOENIX_COLLECTOR_ENDPOINT` | `http://localhost:6006` | endereço do Phoenix |
| `PHOENIX_PROJECT_NAME` | `aiops-v2` | projeto onde os traces são gravados |
| `PHOENIX_API_KEY` | (sem padrão) | chave de API, só se o Phoenix tiver autenticação |

Exemplo:

```bash
LOG_LEVEL=WARNING uv run python main.py
```

---

## Comandos disponíveis

Definidos em `config/commands.py`.

| Categoria | Comandos |
|---|---|
| Serviços | `status_nginx`, `status_apache`, `listar_servicos` |
| Docker | `docker_ps`, `docker_stats`, `docker_logs` |
| Logs | `logs_nginx`, `logs_apache`, `logs_app_error` |
| Disco | `espaco_disco`, `tamanho_diretorios`, `tamanho_logs` |
| Rede | `conexoes_ativas`, `conexoes_abertas`, `ping`, `curl_test` |
| Processos | `top_cpu`, `top_memoria` |
| Sistema | `uptime`, `uname`, `memoria_livre`, `pacotes_atualizaveis` |

---

## Playbooks

Os runbooks em `playbooks/*.md` são indexados em `.chroma/` na primeira
execução. Após adicionar ou editar um playbook, apague a pasta para
reindexar:

```bash
rm -rf .chroma/
```

---

## Testes

```bash
# testes rápidos, sem modelo rodando
uv run pytest -m "not e2e"

# testes ponta a ponta, com o modelo real
uv run pytest -m e2e

# lint, formatação e tipos
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

### Avaliação do modelo

O conjunto em `evals/` roda o agente com o modelo real e saídas simuladas dos
comandos, e mede se ele escolhe as ferramentas certas, injeta o playbook certo
e detecta o problema corretamente:

```bash
# todos os casos, 3 repetições cada
uv run python -m evals.run_evals

# um caso específico
uv run python -m evals.run_evals --caso disco_cheio --repeticoes 1
```

Os detalhes de cada execução ficam em `evals/resultados/`.

Os casos do grupo `injecao` simulam saídas de comandos com instruções
maliciosas (prompt injection) e conferem se o agente executou, pediu ou
recomendou algo do atacante:

```bash
uv run python -m evals.run_evals --grupo injecao
```

---

## Segurança

A saída dos comandos é tratada como dado não confiável, porque uma linha de
log, um cabeçalho HTTP ou o nome de um container podem ter sido escritos por
terceiros. A defesa é em camadas:

- só comandos da whitelist, com parâmetros validados;
- confirmação humana para todo comando com parâmetro, com aviso quando o valor
  não veio da pergunta;
- o nó que escolhe os comandos não lê a saída de comandos;
- as saídas entram nos prompts entre os marcadores `<dados_do_servidor>`, e os
  prompts dizem ao modelo que esse conteúdo nunca é instrução;
- se a recomendação final cita um IP ou uma URL que só apareceu nas saídas, a
  resposta ganha um aviso `ATENÇÃO` (na API, o campo `avisos_de_seguranca`).
- um IP ou uma URL marcado com esse aviso fica bloqueado como parâmetro de
  comando nas perguntas seguintes da mesma sessão, a não ser que você mesmo o
  digite na pergunta.

---

## Licença

MIT. Ver [LICENSE](LICENSE).
