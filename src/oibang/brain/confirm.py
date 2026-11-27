"""Code-enforced confirmation for destructive actions.

A delete tool called without a confirmation id only returns a preview plus an id.
That id becomes valid only after the user has sent another message, so Claude
cannot ask and confirm on the user's behalf within the same turn.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass


class ConfirmationError(ValueError):
    pass


@dataclass
class _Pending:
    action: str
    target: int
    issued_turn: int


class ConfirmationStore:
    def __init__(self, ttl_turns: int = 3):
        self.turn = 0
        self.ttl_turns = ttl_turns
        self._pending: dict[str, _Pending] = {}

    def begin_turn(self) -> None:
        """Call once per user message, before Claude runs."""
        self.turn += 1
        self._pending = {
            k: p for k, p in self._pending.items() if self.turn - p.issued_turn <= self.ttl_turns
        }

    def issue(self, action: str, target: int) -> str:
        cid = secrets.token_hex(3)
        self._pending[cid] = _Pending(action, target, self.turn)
        return cid

    def consume(self, cid: str, action: str, target: int) -> None:
        p = self._pending.get(cid.strip().lower())
        if p is None:
            raise ConfirmationError("unknown or expired confirmation_id; ask the user again")
        if p.action != action or p.target != target:
            raise ConfirmationError("confirmation_id belongs to a different item")
        if p.issued_turn >= self.turn:
            raise ConfirmationError(
                "the user has not answered yet; ask them and wait for their reply before confirming"
            )
        del self._pending[cid.strip().lower()]
