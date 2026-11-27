"""Tasks and reminders stored in SQLite. The database is the source of truth."""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

from ..clock import Clock
from . import recurrence

log = logging.getLogger(__name__)


def _to_db(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds") if dt else None


def _from_db(value: str | None, tz) -> datetime | None:
    return datetime.fromisoformat(value).astimezone(tz) if value else None


class NotFound(LookupError):
    pass


@dataclass(frozen=True)
class Task:
    id: int
    title: str
    notes: str | None
    due_at: datetime | None
    status: str
    created_at: datetime
    completed_at: datetime | None


@dataclass(frozen=True)
class Reminder:
    id: int
    message: str
    task_id: int | None
    rrule: str | None
    anchor_at: datetime | None
    occurrence_at: datetime | None
    next_fire_at: datetime | None
    status: str
    snooze_count: int
    created_at: datetime
    last_fired_at: datetime | None

    @property
    def recurring(self) -> bool:
        return self.rrule is not None


@dataclass(frozen=True)
class FiredReminder:
    """What the scheduler announces when a reminder rings."""

    reminder: Reminder           # state at the time it rang (before advancing)
    missed_by: timedelta         # how late it rang (laptop off/asleep)
    next_occurrence: datetime | None


class Repository:
    def __init__(self, conn: sqlite3.Connection, clock: Clock):
        self.conn = conn
        self.clock = clock
        self._lock = threading.RLock()
        self._listeners: list[Callable[[], None]] = []

    # --- change notifications (the scheduler re-arms on these) --------------
    def on_change(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def _changed(self) -> None:
        for cb in self._listeners:
            try:
                cb()
            except Exception:  # never let a listener break a write
                log.exception("change listener failed")

    def _now(self) -> datetime:
        return self.clock.now()

    def _row_task(self, r: sqlite3.Row) -> Task:
        tz = self.clock.tz
        return Task(
            id=r["id"], title=r["title"], notes=r["notes"], due_at=_from_db(r["due_at"], tz),
            status=r["status"], created_at=_from_db(r["created_at"], tz),
            completed_at=_from_db(r["completed_at"], tz),
        )

    def _row_reminder(self, r: sqlite3.Row) -> Reminder:
        tz = self.clock.tz
        return Reminder(
            id=r["id"], message=r["message"], task_id=r["task_id"], rrule=r["rrule"],
            anchor_at=_from_db(r["anchor_at"], tz), occurrence_at=_from_db(r["occurrence_at"], tz),
            next_fire_at=_from_db(r["next_fire_at"], tz), status=r["status"],
            snooze_count=r["snooze_count"], created_at=_from_db(r["created_at"], tz),
            last_fired_at=_from_db(r["last_fired_at"], tz),
        )

    # --- tasks ---------------------------------------------------------------
    def add_task(self, title: str, due_at: datetime | None = None, notes: str | None = None) -> Task:
        title = title.strip()
        if not title:
            raise ValueError("title must not be empty")
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO tasks (title, notes, due_at, created_at) VALUES (?, ?, ?, ?)",
                (title, notes, _to_db(due_at), _to_db(self._now())),
            )
        self._changed()
        return self.get_task(cur.lastrowid)

    def get_task(self, task_id: int) -> Task:
        row = self.conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise NotFound(f"task #{task_id} not found")
        return self._row_task(row)

    def list_tasks(
        self, status: Literal["open", "done", "all"] = "open", due_before: datetime | None = None
    ) -> list[Task]:
        sql, args = "SELECT * FROM tasks WHERE 1=1", []
        if status != "all":
            sql += " AND status = ?"
            args.append(status)
        if due_before is not None:
            sql += " AND due_at IS NOT NULL AND due_at < ?"
            args.append(_to_db(due_before))
        sql += " ORDER BY due_at IS NULL, due_at, id"
        return [self._row_task(r) for r in self.conn.execute(sql, args)]

    def update_task(
        self, task_id: int, *, title: str | None = None, notes: str | None = None,
        due_at: datetime | None = None, clear_due: bool = False,
    ) -> Task:
        task = self.get_task(task_id)
        new_due = None if clear_due else (due_at if due_at is not None else task.due_at)
        with self._lock:
            self.conn.execute(
                "UPDATE tasks SET title = ?, notes = ?, due_at = ? WHERE id = ?",
                (title.strip() if title else task.title, notes if notes is not None else task.notes,
                 _to_db(new_due), task_id),
            )
        self._changed()
        return self.get_task(task_id)

    def complete_task(self, task_id: int) -> tuple[Task, list[Reminder]]:
        """Mark done and also finish any active reminders linked to it."""
        self.get_task(task_id)
        now = self._now()
        with self._lock:
            self.conn.execute(
                "UPDATE tasks SET status = 'done', completed_at = ? WHERE id = ?", (_to_db(now), task_id)
            )
            linked = [
                self._row_reminder(r)
                for r in self.conn.execute(
                    "SELECT * FROM reminders WHERE task_id = ? AND status = 'active'", (task_id,)
                )
            ]
            self.conn.execute(
                "UPDATE reminders SET status = 'done' WHERE task_id = ? AND status = 'active'", (task_id,)
            )
        self._changed()
        return self.get_task(task_id), linked

    def reopen_task(self, task_id: int) -> Task:
        self.get_task(task_id)
        with self._lock:
            self.conn.execute("UPDATE tasks SET status = 'open', completed_at = NULL WHERE id = ?", (task_id,))
        self._changed()
        return self.get_task(task_id)

    def delete_task(self, task_id: int) -> Task:
        task = self.get_task(task_id)
        with self._lock:
            self.conn.execute(
                "UPDATE reminders SET status = 'cancelled' WHERE task_id = ? AND status = 'active'", (task_id,)
            )
            self.conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self._changed()
        return task

    # --- reminders -----------------------------------------------------------
    def add_reminder(
        self, message: str, fire_at: datetime, rrule: str | None = None, task_id: int | None = None
    ) -> Reminder:
        message = message.strip()
        if not message:
            raise ValueError("message must not be empty")
        if task_id is not None:
            self.get_task(task_id)
        rrule = recurrence.normalize(rrule)
        fire_at = self.clock.to_local(fire_at)
        now = self._now()
        if rrule is None and fire_at <= now - timedelta(minutes=1):
            raise ValueError(f"time {self.clock.human(fire_at)} is already in the past")
        occurrence = fire_at
        if rrule is not None and fire_at <= now:
            # "every day at 07:00" created at 09:00 starts tomorrow
            occurrence = recurrence.next_occurrence(rrule, fire_at, now)
        with self._lock:
            cur = self.conn.execute(
                """INSERT INTO reminders (message, task_id, rrule, anchor_at, occurrence_at,
                                          next_fire_at, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (message, task_id, rrule, _to_db(fire_at), _to_db(occurrence), _to_db(occurrence), _to_db(now)),
            )
        self._changed()
        return self.get_reminder(cur.lastrowid)

    def get_reminder(self, reminder_id: int) -> Reminder:
        row = self.conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        if row is None:
            raise NotFound(f"reminder #{reminder_id} not found")
        return self._row_reminder(row)

    def list_reminders(self, include_inactive: bool = False, until: datetime | None = None) -> list[Reminder]:
        sql, args = "SELECT * FROM reminders WHERE 1=1", []
        if not include_inactive:
            sql += " AND status = 'active'"
        if until is not None:
            sql += " AND next_fire_at IS NOT NULL AND next_fire_at < ?"
            args.append(_to_db(until))
        sql += " ORDER BY status != 'active', next_fire_at, id"
        return [self._row_reminder(r) for r in self.conn.execute(sql, args)]

    def update_reminder(
        self, reminder_id: int, *, message: str | None = None, fire_at: datetime | None = None,
        rrule: str | None = None, clear_repeat: bool = False,
    ) -> Reminder:
        rem = self.get_reminder(reminder_id)
        new_rule = None if clear_repeat else (recurrence.normalize(rrule) if rrule else rem.rrule)
        anchor, occurrence = rem.anchor_at, rem.occurrence_at
        now = self._now()
        if fire_at is not None:
            fire_at = self.clock.to_local(fire_at)
            if new_rule is None and fire_at <= now - timedelta(minutes=1):
                raise ValueError(f"time {self.clock.human(fire_at)} is already in the past")
            anchor = occurrence = fire_at
        if new_rule is not None and (occurrence is None or occurrence <= now):
            occurrence = recurrence.next_occurrence(new_rule, anchor, now)
        with self._lock:
            self.conn.execute(
                """UPDATE reminders SET message = ?, rrule = ?, anchor_at = ?, occurrence_at = ?,
                                        next_fire_at = ?, status = 'active', snooze_count = 0
                   WHERE id = ?""",
                (message.strip() if message else rem.message, new_rule, _to_db(anchor),
                 _to_db(occurrence), _to_db(occurrence), reminder_id),
            )
        self._changed()
        return self.get_reminder(reminder_id)

    def cancel_reminder(self, reminder_id: int) -> Reminder:
        rem = self.get_reminder(reminder_id)
        with self._lock:
            self.conn.execute("UPDATE reminders SET status = 'cancelled' WHERE id = ?", (reminder_id,))
        self._changed()
        return rem

    def finish_reminder(self, reminder_id: int) -> Reminder:
        """User pressed "Selesai": stop a one-shot (recurring ones keep their schedule)."""
        rem = self.get_reminder(reminder_id)
        if not rem.recurring:
            with self._lock:
                self.conn.execute("UPDATE reminders SET status = 'done' WHERE id = ?", (reminder_id,))
            self._changed()
        if rem.task_id is not None:
            try:
                if self.get_task(rem.task_id).status == "open":
                    self.complete_task(rem.task_id)
            except NotFound:
                pass
        return self.get_reminder(reminder_id)

    def snooze(self, reminder_id: int, minutes: int) -> Reminder:
        """Ring again in `minutes`.

        One-shot reminders are re-armed in place. A recurring reminder has already
        moved on to its next occurrence, so the snooze becomes a separate one-shot.
        """
        if minutes < 1:
            raise ValueError("minutes must be >= 1")
        rem = self.get_reminder(reminder_id)
        at = self._now() + timedelta(minutes=minutes)
        if rem.recurring:
            new = self.add_reminder(rem.message, at, task_id=rem.task_id)
            with self._lock:
                self.conn.execute(
                    "UPDATE reminders SET snooze_count = ? WHERE id = ?", (rem.snooze_count + 1, new.id)
                )
            return self.get_reminder(new.id)
        with self._lock:
            self.conn.execute(
                """UPDATE reminders SET status = 'active', next_fire_at = ?, snooze_count = snooze_count + 1
                   WHERE id = ?""",
                (_to_db(at), reminder_id),
            )
        self._changed()
        return self.get_reminder(reminder_id)

    def last_fired(self, within: timedelta | None = None) -> Reminder | None:
        row = self.conn.execute(
            "SELECT * FROM reminders WHERE last_fired_at IS NOT NULL ORDER BY last_fired_at DESC, id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        rem = self._row_reminder(row)
        if within is not None and rem.last_fired_at < self._now() - within:
            return None
        return rem

    # --- scheduler support ---------------------------------------------------
    def next_due_at(self) -> datetime | None:
        row = self.conn.execute(
            "SELECT MIN(next_fire_at) FROM reminders WHERE status = 'active' AND next_fire_at IS NOT NULL"
        ).fetchone()
        return _from_db(row[0], self.clock.tz)

    def due_reminders(self, now: datetime | None = None) -> list[Reminder]:
        now = now or self._now()
        rows = self.conn.execute(
            "SELECT * FROM reminders WHERE status = 'active' AND next_fire_at <= ? ORDER BY next_fire_at, id",
            (_to_db(now),),
        )
        return [self._row_reminder(r) for r in rows]

    def mark_fired(self, reminder_id: int, now: datetime | None = None) -> FiredReminder:
        """Record that a reminder rang, and advance recurring ones past `now`."""
        now = now or self._now()
        rem = self.get_reminder(reminder_id)
        missed_by = max(timedelta(0), now - rem.next_fire_at) if rem.next_fire_at else timedelta(0)
        nxt = None
        with self._lock:
            if rem.recurring:
                base = max(rem.occurrence_at or now, now)
                nxt = recurrence.next_occurrence(rem.rrule, rem.anchor_at, base)
                self.conn.execute(
                    """UPDATE reminders SET last_fired_at = ?, occurrence_at = ?, next_fire_at = ?,
                              status = ? WHERE id = ?""",
                    (_to_db(now), _to_db(nxt), _to_db(nxt), "active" if nxt else "done", reminder_id),
                )
            else:
                self.conn.execute(
                    "UPDATE reminders SET last_fired_at = ?, status = 'done' WHERE id = ?",
                    (_to_db(now), reminder_id),
                )
        self._changed()
        return FiredReminder(reminder=rem, missed_by=missed_by, next_occurrence=nxt)
