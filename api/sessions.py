import threading
from collections import OrderedDict
from typing import Any
from uuid import uuid4


class SessionStore:
    def __init__(self, max_sessions: int = 100, max_turns: int = 5) -> None:
        self.max_sessions = max_sessions
        self.max_turns = max_turns
        self._conversations: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        self._pending: dict[str, str] = {}
        self._lock = threading.Lock()

    def open(self, session_id: str | None) -> str:
        with self._lock:
            if session_id is None or session_id not in self._conversations:
                session_id = session_id or uuid4().hex
                self._conversations[session_id] = []
            self._conversations.move_to_end(session_id)
            while len(self._conversations) > self.max_sessions:
                self._conversations.popitem(last=False)
            return session_id

    def conversation(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._conversations.get(session_id, []))

    def add_turn(self, session_id: str, turn: dict[str, Any]) -> None:
        with self._lock:
            turns = self._conversations.setdefault(session_id, [])
            turns.append(turn)
            del turns[: -self.max_turns]

    def remember_pending(self, diagnosis_id: str, session_id: str) -> None:
        with self._lock:
            self._pending[diagnosis_id] = session_id

    def take_pending(self, diagnosis_id: str) -> str | None:
        with self._lock:
            return self._pending.pop(diagnosis_id, None)
