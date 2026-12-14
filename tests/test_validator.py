from typing import Any, cast

import pytest

from core.validator import (
    ValidationError,
    mount_command,
    validate_parameters,
    validate_tool_name,
)


def test_validate_tool_name_existing_returns_config():
    config = validate_tool_name("memoria_livre")
    assert config["comando"] == "free -h"
    assert config["seguranca"] == "baixa"


def test_validate_tool_name_unknown_raises_error():
    with pytest.raises(ValidationError):
        validate_tool_name("comando_que_nao_existe")


def test_validate_tool_name_rejects_raw_shell_command():
    with pytest.raises(ValidationError):
        validate_tool_name("free -h")


def test_validate_parameters_simple_value_ok():
    assert validate_parameters("nginx") == "nginx"


def test_validate_parameters_empty_raises_error():
    with pytest.raises(ValidationError):
        validate_parameters("")


def test_validate_parameters_none_raises_error():
    with pytest.raises(ValidationError):
        validate_parameters(None)


def test_validate_parameters_only_spaces_raises_error():
    with pytest.raises(ValidationError):
        validate_parameters("   ")


def test_validate_parameters_strips_surrounding_spaces():
    assert validate_parameters("  nginx  ") == "nginx"


@pytest.mark.parametrize(
    "payload",
    [
        "nginx; rm -rf /",
        "nginx && echo pwned",
        "nginx | cat /etc/passwd",
        "`whoami`",
        "$(whoami)",
        "container{1}",
        "container[0]",
        "a\\b",
    ],
)
def test_validate_parameters_blocks_dangerous_characters(payload):
    with pytest.raises(ValidationError):
        validate_parameters(payload)


def test_validate_parameters_allows_inner_space():
    result = validate_parameters("meu container")
    assert result == "'meu container'"


def test_validate_parameters_accepts_number_converting_to_string():
    assert validate_parameters(8080) == "8080"


def test_mount_command_without_parameter():
    command = mount_command("memoria_livre")
    assert command == "free -h"


def test_mount_command_with_valid_parameter():
    command = mount_command("docker_logs", {"container": "nginx"})
    assert command == "docker logs --tail=50 nginx"


def test_mount_command_with_parameter_containing_space():
    command = mount_command("docker_logs", {"container": "meu app"})
    assert command == "docker logs --tail=50 'meu app'"


def test_mount_command_unknown_tool_raises_error():
    with pytest.raises(ValidationError):
        mount_command("comando_que_nao_existe")


def test_mount_command_missing_parameter_raises_error():
    with pytest.raises(ValidationError):
        mount_command("docker_logs")


def test_mount_command_parameter_with_injection_is_blocked():
    with pytest.raises(ValidationError):
        mount_command("ping", {"host": "8.8.8.8; rm -rf /"})


def test_mount_command_string_instead_of_dict_fails():
    with pytest.raises(AttributeError):
        mount_command("curl_test", cast(Any, "https://google.com"))


def test_mount_command_correct_way_to_pass_parameter():
    command = mount_command("curl_test", {"url": "https://google.com"})
    assert "https://google.com" in command
    assert command == "curl -I -s -m 5 https://google.com | head -5"


def test_mount_command_accepts_docker_format_double_braces():
    command = mount_command("docker_stats")
    assert command.startswith("docker stats --no-stream")
    assert "{{.Container}}" in command


def test_simple_placeholder_is_still_detected():
    from core.validator import PLACEHOLDER

    assert PLACEHOLDER.search("ping -c 4 {host}")
    assert not PLACEHOLDER.search("docker stats --format 'table {{.Container}}'")
    assert not PLACEHOLDER.search("ping -c 4 8.8.8.8")
