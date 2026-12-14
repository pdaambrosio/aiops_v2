from core.parser import detect_alerts, detect_threshold_alerts, summarize_result


def test_detects_simple_word():
    assert "error" in detect_alerts("Connection error occurred")


def test_case_insensitive():
    assert "erro" in detect_alerts("ERRO CRÍTICO no serviço")


def test_phrase_with_space_still_works():
    assert "not running" in detect_alerts("service is not running right now")


def test_permission_denied_still_works():
    assert "permission denied" in detect_alerts("Permission denied to access /var/log")


def test_percentage_100_still_works():
    """Caso que o \\b tradicional quebraria, mas o lookaround (?!\\w) resolve."""
    assert "100% packet loss" in detect_alerts(
        "2 packets transmitted, 0 received, 100% packet loss"
    )


def test_no_alert_on_empty_or_none_text():
    assert detect_alerts("") == []
    assert detect_alerts(None) == []


def test_no_alert_on_normal_text():
    assert detect_alerts("tudo funcionando normalmente, sem problemas") == []


# ---------- Casos que ANTES eram falso positivo (o motivo da mudança) ----------


def test_does_not_detect_critical_inside_another_word():
    """
    'critical' é substring de 'hypercritical'. Com o `in` antigo isso
    dava falso positivo. Com o lookaround, não deve mais detectar.
    """
    alerts = detect_alerts("O time foi hypercritical sobre a decisão")
    assert "critical" not in alerts


def test_does_not_detect_dead_inside_deadline():
    """'dead' é substring de 'deadline' -- outro falso positivo clássico."""
    alerts = detect_alerts("O prazo (deadline) do projeto é sexta-feira")
    assert "dead" not in alerts


def test_does_not_detect_erro_inside_another_portuguese_word():
    """'erro' é substring de 'erroneamente', por exemplo."""
    alerts = detect_alerts("O valor foi calculado erroneamente pelo script")
    assert "erro" not in alerts


def test_detects_critical_as_a_standalone_word():
    """Garante que não ficou 'cego demais' -- ainda detecta o caso real."""
    alerts = detect_alerts("Critical: disk usage at 95%")
    assert "critical" in alerts


# ==========================================================================
# Testes de summarize_result
# ==========================================================================


def test_summarize_error_takes_priority_over_stdout():
    """Se houver 'error' (falha de execução), ele tem prioridade no texto exibido."""
    result = {"success": False, "stdout": "algo aqui", "stderr": "", "error": "Command timed out"}
    summary = summarize_result(result)
    assert summary["text"] == "Command timed out"


def test_summarize_stdout_takes_priority_over_stderr():
    """Sem error, stdout não-vazio tem prioridade sobre stderr."""
    result = {"success": True, "stdout": "tudo ok", "stderr": "warning irrelevante", "error": None}
    summary = summarize_result(result)
    assert summary["text"] == "tudo ok"


def test_summarize_uses_stderr_when_stdout_is_empty():
    """Sem error e sem stdout, cai para stderr."""
    result = {"success": False, "stdout": "", "stderr": "connection refused", "error": None}
    summary = summarize_result(result)
    assert summary["text"] == "connection refused"


def test_summarize_placeholder_when_there_is_no_output():
    """Sem error, stdout e stderr vazios -> mensagem padrão amigável."""
    result = {"success": True, "stdout": "", "stderr": "", "error": None}
    summary = summarize_result(result)
    assert summary["text"] == "(sem saída)"


def test_summarize_truncates_by_lines_with_notice():
    """Mais de max_lines linhas -> corta e adiciona linha de aviso com contagem."""
    stdout = "\n".join(f"linha {i}" for i in range(60))
    result = {"success": True, "stdout": stdout, "stderr": "", "error": None}
    summary = summarize_result(result, max_lines=40)
    lines = summary["text"].splitlines()
    assert len(lines) == 41  # 40 linhas de conteúdo + 1 linha de aviso
    assert "20" in lines[-1]  # 60 - 40 = 20 linhas omitidas
    assert "omitidas" in lines[-1]


def test_summarize_does_not_truncate_below_the_limit():
    """Poucas linhas -> não deve truncar nem adicionar aviso."""
    stdout = "\n".join(f"linha {i}" for i in range(5))
    result = {"success": True, "stdout": stdout, "stderr": "", "error": None}
    summary = summarize_result(result, max_lines=40)
    assert len(summary["text"].splitlines()) == 5
    assert "omitidas" not in summary["text"]


def test_summarize_success_normalized_to_bool():
    result = {"success": True, "stdout": "ok", "stderr": "", "error": None}
    summary = summarize_result(result)
    assert summary["success"] is True
    assert isinstance(summary["success"], bool)


def test_summarize_failed_command_adds_synthetic_alert():
    """Quando success=False, 'comando_falhou' deve ser o primeiro alerta.

    Vale mesmo quando não há keyword no texto.
    """
    result = {"success": False, "stdout": "", "stderr": "", "error": "boom"}
    summary = summarize_result(result)
    assert summary["alerts"][0] == "comando_falhou"


def test_summarize_does_not_add_failed_command_on_success():
    result = {"success": True, "stdout": "tudo certo", "stderr": "", "error": None}
    summary = summarize_result(result)
    assert "comando_falhou" not in summary["alerts"]


def test_summarize_alert_source_combines_stdout_stderr_error():
    """
    O texto exibido usa só um campo (por prioridade), mas a DETECÇÃO de alerta
    deve olhar stdout + stderr + error juntos.
    """
    result = {
        "success": True,
        "stdout": "tudo certo",
        "stderr": "connection refused",
        "error": None,
    }
    summary = summarize_result(result)
    assert summary["text"] == "tudo certo"  # texto exibido: só stdout
    assert "refused" in summary["alerts"]  # alerta detectado via stderr


def test_summarize_alert_source_detects_execution_error():
    """Se o campo 'error' contiver uma palavra de alerta, ela também deve ser detectada."""
    result = {"success": False, "stdout": "", "stderr": "", "error": "Command timed out: 30s"}
    summary = summarize_result(result)
    assert "timeout" in summary["alerts"] or "timed out" in summary["alerts"]
    assert "comando_falhou" in summary["alerts"]


def test_summarize_does_not_duplicate_failed_command():
    """dict.fromkeys deve evitar duplicar 'comando_falhou' caso ele já apareça via keyword."""
    result = {"success": False, "stdout": "", "stderr": "", "error": "falha crítica"}
    summary = summarize_result(result)
    assert summary["alerts"].count("comando_falhou") == 1


def test_error_does_not_also_trigger_erro():
    assert detect_alerts("Connection error occurred") == ["error"]


DF = "Filesystem Size Used Avail Use% Mounted on\n/dev/sda1 50G {used}G {avail}G {pct}% /"


def test_disk_at_the_limit_raises_alert():
    assert detect_threshold_alerts(DF.format(used=45, avail=5, pct=90)) == ["disco_acima_de_90%"]


def test_disk_below_the_limit_raises_no_alert():
    assert detect_threshold_alerts(DF.format(used=42, avail=8, pct=89)) == []


def test_snap_at_100_percent_is_ignored():
    output = DF.format(used=10, avail=40, pct=21) + "\n/dev/loop3 64M 64M 0 100% /snap/core20/2318"
    assert detect_threshold_alerts(output) == []


def test_several_full_partitions_raise_a_single_alert():
    output = DF.format(used=48, avail=2, pct=96) + "\n/dev/sdb1 100G 95G 5G 95% /data"
    assert detect_threshold_alerts(output) == ["disco_acima_de_90%"]


PS = "USER PID %CPU %MEM VSZ RSS TTY STAT START TIME COMMAND\n{linhas}"


def test_process_saturating_a_core_raises_alert():
    output = PS.format(linhas="www 4411 98.7 3.2 1000 2000 ? R 10:00 5:00 /usr/bin/php-fpm")
    assert detect_threshold_alerts(output) == ["processo_com_cpu_alta"]


def test_the_ps_line_itself_is_ignored():
    output = PS.format(linhas="user 9001 300 0.0 12640 4996 ? R 18:18 0:00 ps aux --sort=-%cpu")
    assert detect_threshold_alerts(output) == []


def test_load_above_cores_raises_alert(monkeypatch):
    monkeypatch.setattr("core.parser.os.cpu_count", lambda: 4)
    assert detect_threshold_alerts("up 3 days, load average: 6.10, 5.00, 4.20") == [
        "load_acima_dos_nucleos"
    ]


def test_load_below_cores_raises_no_alert(monkeypatch):
    monkeypatch.setattr("core.parser.os.cpu_count", lambda: 4)
    assert detect_threshold_alerts("up 3 days, load average: 3.90, 5.00, 4.20") == []


def test_threshold_empty_text():
    assert detect_threshold_alerts("") == []


def test_summarize_result_includes_numeric_alerts():
    summary = summarize_result(
        {
            "success": True,
            "stdout": DF.format(used=48, avail=2, pct=96),
            "stderr": "",
            "error": None,
        }
    )
    assert "disco_acima_de_90%" in summary["alerts"]
