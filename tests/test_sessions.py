from api.sessions import SessionStore


def test_open_without_id_creates_new_session():
    store = SessionStore()
    assert store.open(None) != store.open(None)


def test_open_with_existing_id_reuses_it():
    store = SessionStore()
    session = store.open(None)
    store.add_turn(session, {"pergunta": "p", "resposta": "r"})

    assert store.open(session) == session
    assert store.conversation(session) == [{"pergunta": "p", "resposta": "r"}]


def test_conversation_keeps_only_the_last_turns():
    store = SessionStore(max_turns=2)
    session = store.open(None)
    for i in range(4):
        store.add_turn(session, {"pergunta": f"p{i}", "resposta": "r"})

    assert [t["pergunta"] for t in store.conversation(session)] == ["p2", "p3"]


def test_oldest_session_is_evicted_over_the_limit():
    store = SessionStore(max_sessions=2)
    first = store.open(None)
    store.open(None)
    store.open(None)

    assert store.conversation(first) == []
    assert first not in store._conversations


def test_conversation_returns_a_copy():
    store = SessionStore()
    session = store.open(None)
    store.conversation(session).append({"pergunta": "intrusa", "resposta": "x"})

    assert store.conversation(session) == []


def test_pending_can_only_be_taken_once():
    store = SessionStore()
    store.remember_pending("diag-1", "sessao-1")

    assert store.take_pending("diag-1") == "sessao-1"
    assert store.take_pending("diag-1") is None
