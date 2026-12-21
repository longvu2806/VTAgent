"""How many questions may run at once: a question holds the GPU for minutes, so one person cannot fill the server,
and a full server refuses a question at once instead of keeping it waiting."""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager

from services.chat.service import ChatError

PER_USER = "Bạn đang có {n} câu hỏi chưa trả lời xong. Hãy đợi một câu xong rồi hỏi tiếp."
FULL = "Hệ thống đang quá tải: đã có {n} câu hỏi đang được trả lời. Hãy thử lại sau ít phút."


class Busy(ChatError):
    """Too many questions running; the message is safe to show."""


class QuestionLimits:
    def __init__(self, per_user: int, total: int):
        self.per_user = per_user
        self.total = total
        self._running: Counter[str] = Counter()  # user -> questions running
        self._mutex = threading.Lock()

    @contextmanager
    def admit(self, user_id: str) -> Iterator[None]:
        with self._mutex:
            if self._running[user_id] >= self.per_user:
                raise Busy(PER_USER.format(n=self.per_user))
            if sum(self._running.values()) >= self.total:
                raise Busy(FULL.format(n=self.total))
            self._running[user_id] += 1
        try:
            yield
        finally:
            with self._mutex:
                self._running[user_id] -= 1
