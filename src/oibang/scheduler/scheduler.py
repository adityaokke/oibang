"""Fires reminders on time.

A single asyncio loop sleeps until the earliest due reminder and wakes early when
the database changes. Nothing lives only in memory, so a restart simply re-reads
the database: reminders that came due while the app was closed fire once
(flagged as missed), and recurring ones move on to their next occurrence.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

from ..clock import Clock
from ..tasks.repository import FiredReminder, Repository

log = logging.getLogger(__name__)

# Re-check at least this often, so laptop sleep/hibernate or clock changes
# can never make a reminder late by more than this.
MAX_SLEEP = 30.0
LATE_THRESHOLD = timedelta(minutes=2)


class ReminderScheduler:
    def __init__(self, repo: Repository, clock: Clock,
                 on_fire: Callable[[FiredReminder, bool], Awaitable[None]],
                 missed_grace: timedelta = timedelta(hours=12)):
        self.repo = repo
        self.clock = clock
        self.on_fire = on_fire          # (fired, was_missed)
        self.missed_grace = missed_grace
        self._wake = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        repo.on_change(self.poke)

    def poke(self) -> None:
        """Thread-safe: re-evaluate the next due time (called on every DB change)."""
        if self._loop is None:
            return
        try:
            if asyncio.get_running_loop() is self._loop:
                self._wake.set()
                return
        except RuntimeError:
            pass
        self._loop.call_soon_threadsafe(self._wake.set)

    async def tick(self) -> list[FiredReminder]:
        """Fire everything that is due now. Returns what fired (tests use this)."""
        now = self.clock.now()
        fired: list[FiredReminder] = []
        for rem in self.repo.due_reminders(now):
            result = self.repo.mark_fired(rem.id, now)
            late = result.missed_by > LATE_THRESHOLD
            if late and result.missed_by > self.missed_grace:
                log.info("skipping reminder #%s, missed by %s", rem.id, result.missed_by)
                continue
            fired.append(result)
            try:
                await self.on_fire(result, late)
            except Exception:
                log.exception("announcing reminder #%s failed", rem.id)
        return fired

    def seconds_until_next(self) -> float:
        nxt = self.repo.next_due_at()
        if nxt is None:
            return MAX_SLEEP
        return max(0.0, min(MAX_SLEEP, (nxt - self.clock.now()).total_seconds()))

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        log.info("scheduler started; next reminder at %s", self.repo.next_due_at())
        while True:
            self._wake.clear()
            await self.tick()
            delay = self.seconds_until_next()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=delay + 0.05)
            except TimeoutError:
                pass
