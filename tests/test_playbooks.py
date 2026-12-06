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
def collection(monkeypatch):
    def _use(distance):
        monkeypatch.setattr(playbooks, "get_collection", lambda: FakeCollection(distance))

    return _use


def test_playbook_within_threshold_is_returned_and_logged_by_name(collection, caplog):
    collection(PLAYBOOK_MAX_DISTANCE - 0.1)

    with caplog.at_level("INFO"):
        texto = playbooks.search_playbook("disco cheio")

    assert texto is not None
    assert texto.startswith("# Disco cheio")
    assert "candidato disco_cheio" in caplog.text


def test_playbook_too_far_is_not_returned_but_is_logged(collection, caplog):
    collection(PLAYBOOK_MAX_DISTANCE + 0.1)

    with caplog.at_level("INFO"):
        texto = playbooks.search_playbook("pergunta sem relação")

    assert texto is None
    assert "mais próximo: disco_cheio" in caplog.text
