import pytest

from oibang.tasks import db
from oibang.tasks.repository import NotFound, Repository
from tests.conftest import at


def test_task_lifecycle(repo):
    t = repo.add_task("bayar listrik", due_at=at(28, 8))
    repo.add_task("beli kopi")
    assert [x.title for x in repo.list_tasks()] == ["bayar listrik", "beli kopi"]  # dated first

    repo.update_task(t.id, due_at=at(29, 8))
    assert repo.get_task(t.id).due_at == at(29, 8)
    repo.update_task(t.id, clear_due=True)
    assert repo.get_task(t.id).due_at is None

    done, _ = repo.complete_task(t.id)
    assert done.status == "done" and done.completed_at is not None
    assert [x.title for x in repo.list_tasks("open")] == ["beli kopi"]
    assert repo.reopen_task(t.id).status == "open"

    repo.delete_task(t.id)
    with pytest.raises(NotFound):
        repo.get_task(t.id)


def test_empty_title_rejected(repo):
    with pytest.raises(ValueError):
        repo.add_task("   ")


def test_one_shot_reminder_fires_once(repo, clock):
    r = repo.add_reminder("10 menit lagi meeting", at(27, 14, 50))
    assert repo.due_reminders() == []
    clock.set(at(27, 14, 50))
    assert [x.id for x in repo.due_reminders()] == [r.id]
    fired = repo.mark_fired(r.id)
    assert fired.next_occurrence is None
    assert repo.get_reminder(r.id).status == "done"
    assert repo.due_reminders() == []
    assert repo.last_fired().id == r.id


def test_past_one_shot_rejected(repo):
    with pytest.raises(ValueError, match="past"):
        repo.add_reminder("telat", at(27, 8))


def test_recurring_reminder_advances(repo, clock):
    r = repo.add_reminder("minum obat", at(27, 20), rrule="daily")
    clock.set(at(27, 20))
    fired = repo.mark_fired(r.id)
    assert fired.next_occurrence == at(28, 20)
    rem = repo.get_reminder(r.id)
    assert rem.status == "active" and rem.next_fire_at == at(28, 20)


def test_recurring_created_after_todays_time_starts_tomorrow(repo):
    # it is 09:00; "every day at 07:00" should first ring tomorrow
    r = repo.add_reminder("olahraga", at(27, 7), rrule="daily")
    assert r.next_fire_at == at(28, 7)


def test_missed_recurring_fires_once_then_moves_to_future(repo, clock):
    r = repo.add_reminder("standup", at(27, 10), rrule="daily")
    clock.set(at(30, 9))  # laptop was off for days
    due = repo.due_reminders()
    assert [x.id for x in due] == [r.id]
    fired = repo.mark_fired(r.id)
    assert fired.missed_by > fired.missed_by.__class__(days=2)
    assert repo.get_reminder(r.id).next_fire_at == at(30, 10)  # next future one, no backlog
    assert repo.due_reminders() == []


def test_snooze_one_shot(repo, clock):
    r = repo.add_reminder("bayar listrik", at(27, 10))
    clock.set(at(27, 10))
    repo.mark_fired(r.id)
    s = repo.snooze(r.id, 10)
    assert s.id == r.id and s.status == "active" and s.snooze_count == 1
    assert s.next_fire_at == at(27, 10, 10)


def test_snooze_recurring_creates_one_shot(repo, clock):
    r = repo.add_reminder("minum obat", at(27, 20), rrule="daily")
    clock.set(at(27, 20))
    repo.mark_fired(r.id)
    s = repo.snooze(r.id, 15)
    assert s.id != r.id and s.rrule is None and s.next_fire_at == at(27, 20, 15)
    assert repo.get_reminder(r.id).next_fire_at == at(28, 20)  # series untouched


def test_complete_task_finishes_linked_reminders(repo):
    t = repo.add_task("kirim laporan", due_at=at(28, 17))
    r = repo.add_reminder("kirim laporan", at(28, 16), task_id=t.id)
    _, linked = repo.complete_task(t.id)
    assert [x.id for x in linked] == [r.id]
    assert repo.get_reminder(r.id).status == "done"


def test_finish_reminder_completes_task(repo, clock):
    t = repo.add_task("bayar listrik")
    r = repo.add_reminder("bayar listrik", at(27, 10), task_id=t.id)
    clock.set(at(27, 10))
    repo.mark_fired(r.id)
    repo.finish_reminder(r.id)
    assert repo.get_task(t.id).status == "done"


def test_reminders_survive_restart(tmp_path, clock):
    path = tmp_path / "oibang.db"
    conn = db.connect(path)
    Repository(conn, clock).add_reminder("meeting", at(27, 14, 50))
    conn.close()

    conn2 = db.connect(path)
    repo2 = Repository(conn2, clock)
    assert repo2.next_due_at() == at(27, 14, 50)
    conn2.close()


def test_change_listener_called(repo):
    calls = []
    repo.on_change(lambda: calls.append(1))
    repo.add_task("x")
    assert calls
