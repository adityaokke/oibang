from datetime import timedelta

from oibang.notify.announcer import in_quiet_hours, spoken_text
from oibang.scheduler.scheduler import ReminderScheduler
from tests.conftest import at


def make_scheduler(repo, clock, grace_hours=12):
    log = []

    async def on_fire(fired, missed):
        log.append((fired.reminder.id, missed))

    return ReminderScheduler(repo, clock, on_fire, timedelta(hours=grace_hours)), log


async def test_fires_on_time_not_early(repo, clock):
    s, log = make_scheduler(repo, clock)
    r = repo.add_reminder("meeting", at(27, 14, 50))
    clock.set(at(27, 14, 49, ))
    assert await s.tick() == []
    clock.set(at(27, 14, 50))
    await s.tick()
    assert log == [(r.id, False)]
    await s.tick()
    assert len(log) == 1  # only once


async def test_missed_while_off_is_flagged(repo, clock):
    s, log = make_scheduler(repo, clock)
    r = repo.add_reminder("meeting", at(27, 10))
    clock.set(at(27, 13))  # app started 3 hours late
    await s.tick()
    assert log == [(r.id, True)]


async def test_missed_beyond_grace_is_skipped(repo, clock):
    s, log = make_scheduler(repo, clock, grace_hours=12)
    r = repo.add_reminder("meeting", at(27, 10))
    clock.set(at(29, 10))
    await s.tick()
    assert log == []
    assert repo.get_reminder(r.id).status == "done"


async def test_sleep_time_until_next(repo, clock):
    s, _ = make_scheduler(repo, clock)
    assert s.seconds_until_next() == 30.0  # nothing scheduled -> periodic re-check
    repo.add_reminder("soon", clock.now() + timedelta(seconds=5))
    assert 4.9 < s.seconds_until_next() <= 5


def test_quiet_hours_wraps_midnight():
    from datetime import time
    q = (time(22), time(7))
    assert in_quiet_hours(at(27, 23), *q)
    assert in_quiet_hours(at(27, 3), *q)
    assert not in_quiet_hours(at(27, 7), *q)
    assert not in_quiet_hours(at(27, 12), *q)
    assert not in_quiet_hours(at(27, 23), None, None)


def test_spoken_text_variants(repo, clock):
    r = repo.add_reminder("10 menit lagi meeting sama klien", at(27, 10))
    clock.set(at(27, 10))
    fired = repo.mark_fired(r.id)
    assert spoken_text(fired, False) == "Bang, 10 menit lagi meeting sama klien!"
    assert spoken_text(fired, True).startswith("Bang, tadi kelewatan")
    repo.snooze(r.id, 10)
    clock.advance(minutes=10)
    fired2 = repo.mark_fired(r.id)
    assert spoken_text(fired2, False).startswith("Bang, diingetin lagi")
