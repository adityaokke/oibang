from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from oibang.brain.confirm import ConfirmationStore
from oibang.clock import FakeClock
from oibang.tasks import db
from oibang.tasks.repository import Repository

JKT = ZoneInfo("Asia/Jakarta")


@pytest.fixture
def clock():
    # Friday 27 Nov 2026, 09:00 WIB
    return FakeClock(datetime(2026, 11, 27, 9, 0, tzinfo=JKT), JKT)


@pytest.fixture
def repo(clock):
    conn = db.connect(":memory:")
    yield Repository(conn, clock)
    conn.close()


@pytest.fixture
def confirm():
    return ConfirmationStore()


def at(day: int, hour: int, minute: int = 0, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=JKT)
