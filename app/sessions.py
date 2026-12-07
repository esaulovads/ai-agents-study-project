"""Server-side dialog sessions for the API.

The client sends only `session_id` and the new message; the history (incl. tool results with
pending refunds) lives here, so the client cannot forge a "confirmation" or an earlier tool result.

Honest limits: the store is in process memory. Sessions are lost on restart and are not shared
between several workers/containers (run ONE worker). Idle sessions expire (TTL), the number of
sessions and the length of a dialog are capped.
"""

import threading
import time
import uuid
from dataclasses import dataclass, field


@dataclass
class Session:
    id: str
    messages: list[dict] = field(default_factory=list)  # OpenAI format, without the system prompt
    confirmed: set[str] = field(default_factory=set)    # confirmation_ids already executed via /confirm
    last_used: float = 0.0
    lock: threading.Lock = field(default_factory=threading.Lock)  # one request per session at a time


class SessionStore:
    def __init__(self, ttl_s: int, max_sessions: int, clock=time.monotonic):
        self.ttl_s, self.max_sessions, self._clock = ttl_s, max_sessions, clock
        self._items: dict[str, Session] = {}
        self._lock = threading.Lock()

    def _expire(self) -> None:
        now = self._clock()
        for sid in [k for k, s in self._items.items() if now - s.last_used > self.ttl_s]:
            del self._items[sid]

    def create(self) -> Session:
        with self._lock:
            self._expire()
            if len(self._items) >= self.max_sessions:  # drop the least recently used one
                oldest = min(self._items.values(), key=lambda s: s.last_used)
                del self._items[oldest.id]
            s = Session(id=uuid.uuid4().hex, last_used=self._clock())
            self._items[s.id] = s
            return s

    def get(self, session_id: str) -> Session | None:
        """The session, or None if it never existed or has expired."""
        with self._lock:
            self._expire()
            s = self._items.get(session_id)
            if s:
                s.last_used = self._clock()
            return s
