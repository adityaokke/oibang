import pytest

from oibang.tasks import recurrence
from tests.conftest import at


def test_presets_normalize():
    assert recurrence.normalize("daily") == "FREQ=DAILY"
    assert recurrence.normalize("Weekdays") == "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"
    assert recurrence.normalize(None) is None
    assert recurrence.normalize("") is None
    assert recurrence.normalize("RRULE:freq=weekly;byday=mo,we") == "FREQ=WEEKLY;BYDAY=MO,WE"


@pytest.mark.parametrize("bad", ["every tuesday", "FREQ=SOMETIMES", "DTSTART:20260101T000000\nFREQ=DAILY"])
def test_invalid_rules_rejected(bad):
    with pytest.raises(recurrence.RecurrenceError):
        recurrence.normalize(bad)


def test_weekdays_skip_weekend():
    rule = recurrence.normalize("weekdays")
    # Friday 27 Nov 07:00 -> next is Monday 30 Nov 07:00 (Sat/Sun skipped)
    nxt = recurrence.next_occurrence(rule, at(26, 7), at(27, 7))
    assert nxt == at(30, 7)


def test_daily_keeps_time_of_day_and_timezone():
    nxt = recurrence.next_occurrence("FREQ=DAILY", at(20, 7, 30), at(27, 9))
    assert nxt == at(28, 7, 30)
    assert nxt.tzinfo == at(1, 1).tzinfo


def test_describe():
    assert recurrence.describe(None) == "sekali"
    assert recurrence.describe("FREQ=DAILY") == "tiap hari"
