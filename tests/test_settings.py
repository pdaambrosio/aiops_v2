import requests

from config import settings


def test_show_configs_alinha_os_dois_pontos(capsys):
    settings.show_configs()
    linhas = [linha for linha in capsys.readouterr().out.splitlines() if ":" in linha]

    colunas = {linha.index(":") for linha in linhas}
    assert len(colunas) == 1, linhas


def test_validate_config_sem_servidor_nao_cita_o_ollama(monkeypatch, capsys):
    def get_quebrado(*args, **kwargs):
        raise requests.ConnectionError("recusado")

    monkeypatch.setattr(requests, "get", get_quebrado)

    assert settings.validate_config() is False
    saida = capsys.readouterr().out
    assert "servidor de modelos" in saida
    assert "Ollama" not in saida
