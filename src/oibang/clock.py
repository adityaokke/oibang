"""Time source. Everything asks the clock for "now" so tests can control time."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo

HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
TZ_NAMES = {7: "WIB", 8: "WITA", 9: "WIT"}


class Clock:
    def __init__(self, tz: tzinfo):
        self.tz = tz

    def now(self) -> datetime:
        return datetime.now(self.tz)

    # --- conversions -------------------------------------------------------
    def to_local(self, dt: datetime) -> datetime:
        return dt.astimezone(self.tz)

    def parse_local(self, value: str) -> datetime:
        """Parse an ISO datetime from Claude. Naive values are local time."""
        value = value.strip().replace(" ", "T", 1)
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=self.tz)
        return dt.astimezone(self.tz)

    def tz_label(self, dt: datetime | None = None) -> str:
        dt = dt or self.now()
        offset = dt.utcoffset() or timedelta(0)
        hours = offset.total_seconds() / 3600
        return TZ_NAMES.get(int(hours), dt.strftime("UTC%z")) if hours == int(hours) else dt.strftime("UTC%z")

    def human(self, dt: datetime, with_date: bool = True) -> str:
        """e.g. 'Jumat, 27 Nov 2026 14.05 WIB'."""
        d = self.to_local(dt)
        t = f"{d.hour:02d}.{d.minute:02d}"
        if not with_date:
            return t
        return f"{HARI[d.weekday()]}, {d.day} {BULAN[d.month - 1]} {d.year} {t} {self.tz_label(d)}"


class FakeClock(Clock):
    """Manually advanced clock for tests."""

    def __init__(self, start: datetime, tz: tzinfo | None = None):
        super().__init__(tz or start.tzinfo or timezone.utc)
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance(self, **kwargs) -> datetime:
        self._now += timedelta(**kwargs)
        return self._now

    def set(self, dt: datetime) -> None:
        self._now = dt
