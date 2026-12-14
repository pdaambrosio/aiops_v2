import requests

from config import settings


def test_show_configs_aligns_the_colons(capsys):
    settings.show_configs()
    linhas = [line for line in capsys.readouterr().out.splitlines() if ":" in line]

    columns = {line.index(":") for line in linhas}
    assert len(columns) == 1, linhas


def test_validate_config_without_server_does_not_mention_ollama(monkeypatch, capsys):
    def broken_get(*args, **kwargs):
        raise requests.ConnectionError("recusado")

    monkeypatch.setattr(requests, "get", broken_get)

    assert settings.validate_config() is False
    output = capsys.readouterr().out
    assert "servidor de modelos" in output
    assert "Ollama" not in output
