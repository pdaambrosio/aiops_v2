import pytest

from config import PLAYBOOK_MAX_DISTANCE
from rag import playbooks


class FakeCollection:
    def __init__(self, distance):
        self.distance = distance

    def count(self):
        return 1

    def query(self, query_texts, n_results):
        return {
            "ids": [["disco_cheio"]],
            "documents": [["# Disco cheio\nSintoma: ..."]],
            "distances": [[self.distance]],
        }


@pytest.fixture
def colecao(monkeypatch):
    def _usar(distance):
        monkeypatch.setattr(playbooks, "get_collection", lambda: FakeCollection(distance))

    return _usar


def test_playbook_dentro_do_limiar_e_devolvido_e_logado_pelo_nome(colecao, caplog):
    colecao(PLAYBOOK_MAX_DISTANCE - 0.1)

    with caplog.at_level("INFO"):
        texto = playbooks.search_playbook("disco cheio")

    assert texto is not None
    assert texto.startswith("# Disco cheio")
    assert "candidato disco_cheio" in caplog.text


def test_playbook_longe_demais_nao_e_devolvido_mas_aparece_no_log(colecao, caplog):
    colecao(PLAYBOOK_MAX_DISTANCE + 0.1)

    with caplog.at_level("INFO"):
        texto = playbooks.search_playbook("pergunta sem relação")

    assert texto is None
    assert "mais próximo: disco_cheio" in caplog.text
