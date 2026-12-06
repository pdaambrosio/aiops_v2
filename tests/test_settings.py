import requests

from config import settings


def test_show_configs_aligns_the_colons(capsys):
    settings.show_configs()
    linhas = [linha for linha in capsys.readouterr().out.splitlines() if ":" in linha]

    colunas = {linha.index(":") for linha in linhas}
    assert len(colunas) == 1, linhas


def test_validate_config_without_server_does_not_mention_ollama(monkeypatch, capsys):
    def broken_get(*args, **kwargs):
        raise requests.ConnectionError("recusado")

    monkeypatch.setattr(requests, "get", broken_get)

    assert settings.validate_config() is False
    saida = capsys.readouterr().out
    assert "servidor de modelos" in saida
    assert "Ollama" not in saida
