"""Builds the daily briefing data that Claude turns into a short spoken summary."""

from __future__ import annotations

from datetime import datetime, timedelta

from ..clock import Clock
from . import recurrence
from .repository import Repository


def build_briefing(repo: Repository, clock: Clock, now: datetime | None = None) -> str:
    now = clock.to_local(now or clock.now())
    start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_of_day = start_of_day + timedelta(days=1)
    tomorrow_end = end_of_day + timedelta(days=1)

    open_tasks = repo.list_tasks("open")
    overdue = [t for t in open_tasks if t.due_at and t.due_at < now]
    today = [t for t in open_tasks if t.due_at and now <= t.due_at < end_of_day]
    tomorrow = [t for t in open_tasks if t.due_at and end_of_day <= t.due_at < tomorrow_end]
    undated = [t for t in open_tasks if not t.due_at]
    reminders_today = repo.list_reminders(until=end_of_day)

    lines = [f"Sekarang: {clock.human(now)}"]

    def section(title: str, items: list[str]) -> None:
        lines.append(f"\n{title} ({len(items)}):")
        lines.extend(f"- {i}" for i in items) if items else lines.append("- (kosong)")

    section("TELAT / overdue", [f"#{t.id} {t.title} (deadline {clock.human(t.due_at)})" for t in overdue])
    section("Tugas hari ini", [f"#{t.id} {t.title} jam {clock.human(t.due_at, False)}" for t in today])
    section(
        "Pengingat sisa hari ini",
        [f"#{r.id} jam {clock.human(r.next_fire_at, False)}: {r.message} ({recurrence.describe(r.rrule)})"
         for r in reminders_today],
    )
    section("Tugas besok", [f"#{t.id} {t.title} jam {clock.human(t.due_at, False)}" for t in tomorrow])
    section("Tugas tanpa deadline", [f"#{t.id} {t.title}" for t in undated[:10]])
    if len(undated) > 10:
        lines.append(f"- ...dan {len(undated) - 10} lagi")
    return "\n".join(lines)
