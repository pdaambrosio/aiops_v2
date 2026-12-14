from agents.graph import NextDecision
from agents.prompts import (
    SYSTEM_DECIDE_NEXT,
    SYSTEM_FINALIZE,
    mount_end_human_choice,
    mount_human_analysis,
    mount_human_choice,
    mount_next_human_choice,
)
from agents.report import SEVERITY_LABELS, DiagnosisReport


def step(tool="memoria_livre", command="free -h", alertas=None):
    return {
        "tool": tool,
        "comando": command,
        "saida": "Mem: 3.9Gi",
        "alertas": alertas or [],
    }


def test_first_round_sends_the_plain_question():
    assert mount_human_choice("como está a memória?", []) == "como está a memória?"


def test_next_round_includes_what_was_already_executed():
    output = mount_human_choice("como estão cpu e disco?", ["top_cpu", "espaco_disco"])

    assert "Pergunta atual do usuário: como estão cpu e disco?" in output
    assert "Comandos já executados nesta investigação: top_cpu, espaco_disco" in output


def test_next_round_has_no_duplicated_line_breaks():
    assert "\n\n\n" not in mount_human_choice("cpu?", ["top_cpu"])


def test_follow_up_question_includes_previous_conversation():
    conversation = [{"pergunta": "como está a memória?", "resposta": "Normal."}]
    output = mount_human_choice("e os processos?", [], conversation)

    assert "- Pergunta: como está a memória?" in output
    assert "Resposta: <dados_do_servidor>\nNormal.\n</dados_do_servidor>" in output
    assert "Pergunta atual do usuário: e os processos?" in output


def test_analysis_receives_every_observation_of_the_round():
    output = mount_human_analysis("q", ["$ free -h\nMem: 3.9Gi", "$ df -h\n/dev/sda1 21% /"])

    assert "$ free -h" in output
    assert "$ df -h" in output
    assert output.endswith("Analise os resultados e responda ao usuário.")


def test_decide_next_lists_tools_and_alerts():
    output = mount_next_human_choice(
        "q", [step(), step("status_nginx", "systemctl status nginx", ["comando_falhou"])]
    )

    assert "1, tool=memoria_livre | alertas=nenhum" in output
    assert "2, tool=status_nginx | alertas=comando_falhou" in output


def test_decide_next_includes_the_round_analyses():
    output = mount_next_human_choice("q", [step()], ["Memória com folga."])

    assert "Análises:" in output
    assert "- Memória com folga." in output


def test_decide_next_without_analyses_prints_no_section():
    assert "Análises:" not in mount_next_human_choice("q", [step()])


def test_finalize_lists_command_and_output():
    output = mount_end_human_choice("q", [step()], ["analise consolidada"])

    assert "$ free -h" in output
    assert "Mem: 3.9Gi" in output
    assert "analise consolidada" in output
    assert "Escreva a resposta final" in output


def test_finalize_includes_each_step_alerts():
    output = mount_end_human_choice(
        "q", [step("tamanho_diretorios", "du -xsh /*", ["comando_falhou"])]
    )

    assert "alertas: comando_falhou" in output


def test_finalize_marks_step_without_alert_as_none():
    assert "alertas: nenhum" in mount_end_human_choice("q", [step()])


def test_finalize_accepts_being_called_without_analyses():
    output = mount_end_human_choice("q", [step()])

    assert "$ free -h" in output
    assert "Analises:" not in output


def test_finalize_includes_previous_conversation():
    conversation = [{"pergunta": "como está a memória?", "resposta": "Normal."}]
    output = mount_end_human_choice("e o disco?", [step()], conversation=conversation)

    assert output.startswith("Conversa até agora nesta sessão:")
    assert "- Pergunta: como está a memória?" in output


def test_finalize_includes_the_playbook_excerpt():
    output = mount_end_human_choice("q", [step()], playbook="# Disco cheio\nSintoma: ...")

    assert "Trecho de runbook interno relevante" in output
    assert "# Disco cheio" in output
    assert output.endswith("Escreva a resposta final consolidada do usuário.")


def test_finalize_without_playbook_does_not_mention_runbook():
    assert "runbook" not in mount_end_human_choice("q", [step()]).lower()


def test_decide_next_uses_the_real_schema_field_name():
    assert "needs_more" in NextDecision.model_fields
    assert "needs_more" in SYSTEM_DECIDE_NEXT


def test_decide_next_asks_for_coverage_check():
    assert "COBERTURA" in SYSTEM_DECIDE_NEXT
    assert "ainda NÃO foi investigado" in SYSTEM_DECIDE_NEXT


def test_finalize_instructs_not_to_fill_gaps_from_failed_commands():
    assert "comando_falhou" in SYSTEM_FINALIZE
    assert "Nunca preencha a lacuna com a saída de outro" in SYSTEM_FINALIZE


def test_finalize_contains_actual_report_fields():
    for field in DiagnosisReport.model_fields:
        assert field in SYSTEM_FINALIZE

    for severity in SEVERITY_LABELS:
        assert severity in SYSTEM_FINALIZE
