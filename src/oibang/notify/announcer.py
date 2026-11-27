"""Turns a fired reminder into a toast + sound (+ voice from Phase 2)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, time

from ..clock import Clock
from ..config import NotifyConfig, RemindersConfig
from ..tasks.repository import FiredReminder, Repository
from .sound import SoundPlayer
from .toast import Toaster

log = logging.getLogger(__name__)


def in_quiet_hours(now: datetime, start: time | None, end: time | None) -> bool:
    if start is None or end is None or start == end:
        return False
    t = now.time()
    return start <= t < end if start < end else (t >= start or t < end)


def spoken_text(fired: FiredReminder, missed: bool) -> str:
    msg = fired.reminder.message.strip().rstrip(".!")
    if missed:
        return f"Bang, tadi kelewatan nih: {msg}."
    if fired.reminder.snooze_count > 0:
        return f"Bang, diingetin lagi nih: {msg}!"
    return f"Bang, {msg}!"


class Announcer:
    def __init__(self, notify_cfg: NotifyConfig, reminders_cfg: RemindersConfig, clock: Clock,
                 repo: Repository, toaster: Toaster | None, sound: SoundPlayer | None,
                 speak: Callable[[str], Awaitable[None]] | None = None,
                 echo: Callable[[str], None] | None = None):
        self.cfg = notify_cfg
        self.rcfg = reminders_cfg
        self.clock = clock
        self.repo = repo
        self.toaster = toaster
        self.sound = sound
        self.speak = speak      # set in Phase 2 (text-to-speech)
        self.echo = echo        # e.g. print to the chat console

    def _snooze(self, reminder_id: int) -> None:
        try:
            r = self.repo.snooze(reminder_id, self.rcfg.snooze_minutes)
            log.info("snoozed reminder #%s from notification", r.id)
        except Exception:
            log.exception("snooze from notification failed")

    def _finish(self, reminder_id: int) -> None:
        try:
            self.repo.finish_reminder(reminder_id)
            log.info("finished reminder #%s from notification", reminder_id)
        except Exception:
            log.exception("finish from notification failed")

    async def announce(self, fired: FiredReminder, missed: bool) -> None:
        rem = fired.reminder
        text = spoken_text(fired, missed)
        log.info("reminder #%s fired%s: %s", rem.id, " (missed)" if missed else "", rem.message)
        if self.echo:
            self.echo(text)
        quiet = in_quiet_hours(self.clock.now(), self.cfg.quiet_hours_start, self.cfg.quiet_hours_end)

        if self.toaster:
            when = self.clock.human(rem.next_fire_at or self.clock.now(), with_date=False)
            await self.toaster.show(
                "Oibang" + (" (kelewatan)" if missed else ""),
                f"{text}\n{when}",
                buttons=[(f"Tunda {self.rcfg.snooze_minutes} menit", lambda: self._snooze(rem.id)),
                         ("Selesai", lambda: self._finish(rem.id))],
            )
        if quiet:
            log.info("quiet hours: no sound/voice")
            return
        if self.sound and self.cfg.sound:
            await self.sound.play("alert")
        if self.speak:
            try:
                await self.speak(text)
            except Exception:
                log.exception("speaking reminder failed")
