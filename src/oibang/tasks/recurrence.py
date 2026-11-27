"""Recurring reminder rules (RFC 5545 RRULE via python-dateutil)."""

from __future__ import annotations

from datetime import datetime

from dateutil.rrule import rrulestr

PRESETS: dict[str, str] = {
    "daily": "FREQ=DAILY",
    "weekdays": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
    "weekends": "FREQ=WEEKLY;BYDAY=SA,SU",
    "weekly": "FREQ=WEEKLY",
    "monthly": "FREQ=MONTHLY",
    "yearly": "FREQ=YEARLY",
}

_LABELS: dict[str, str] = {
    "FREQ=DAILY": "tiap hari",
    "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR": "tiap hari kerja",
    "FREQ=WEEKLY;BYDAY=SA,SU": "tiap akhir pekan",
    "FREQ=WEEKLY": "tiap minggu",
    "FREQ=MONTHLY": "tiap bulan",
    "FREQ=YEARLY": "tiap tahun",
}


class RecurrenceError(ValueError):
    pass


def normalize(repeat: str | None) -> str | None:
    """Turn a preset name or RRULE into a validated RRULE (without DTSTART)."""
    if repeat is None or not repeat.strip() or repeat.strip().lower() in ("none", "no", "once"):
        return None
    value = repeat.strip()
    rule = PRESETS.get(value.lower())
    if rule is None:
        rule = value.upper().removeprefix("RRULE:")
        if "DTSTART" in rule:
            raise RecurrenceError("RRULE must not contain DTSTART")
        try:
            rrulestr(rule, dtstart=datetime(2026, 1, 1))
        except (ValueError, TypeError) as e:
            raise RecurrenceError(f"invalid repeat rule {repeat!r}: {e}") from e
    return rule


def next_occurrence(rule: str, anchor: datetime, after: datetime) -> datetime | None:
    """Next occurrence strictly after `after`.

    Works in local wall-clock time (so "every day at 07:00" stays at 07:00 across
    DST changes), then re-attaches the anchor's timezone.
    """
    tz = anchor.tzinfo
    naive_anchor = anchor.replace(tzinfo=None)
    naive_after = after.astimezone(tz).replace(tzinfo=None)
    nxt = rrulestr(rule, dtstart=naive_anchor).after(naive_after, inc=False)
    return nxt.replace(tzinfo=tz) if nxt else None


def describe(rule: str | None) -> str:
    if not rule:
        return "sekali"
    return _LABELS.get(rule, rule)
