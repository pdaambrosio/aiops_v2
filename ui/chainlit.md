# aiops_v2

Agente de diagnóstico de servidor Linux. Faça uma pergunta em português sobre o
servidor ("como estão a memória e o disco?", "o nginx está rodando?").

- Os comandos rodam a partir de uma whitelist, validados antes de executar.
- Comandos com parâmetro (`ping`, `curl_test`, `docker_logs`) pedem a sua
  aprovação antes de rodar.
- Se a recomendação final citar um IP ou uma URL que só apareceu na saída dos
  comandos, a resposta traz um aviso de ATENÇÃO.

Esta interface conversa com a API do agente (`uv run python -m api`).
