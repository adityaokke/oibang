"""Tool handlers tested directly, without calling Claude."""

import pytest

from oibang.brain.confirm import ConfirmationError
from oibang.brain.tools import build_tools, tool_names
from tests.conftest import at


@pytest.fixture
def tools(repo, clock, confirm):
    return {t.name: t.handler for t in build_tools(repo, clock, confirm)}


def text(result):
    return result["content"][0]["text"]


async def test_tool_names(repo, clock, confirm):
    names = tool_names(build_tools(repo, clock, confirm))
    assert "mcp__oibang__add_reminder" in names and len(names) == 11


async def test_add_and_list_reminder(tools, repo):
    res = await tools["add_reminder"]({"message": "10 menit lagi meeting", "remind_at": "2026-11-27T14:50"})
    assert "is_error" not in res
    assert repo.list_reminders()[0].next_fire_at == at(27, 14, 50)
    listing = text(await tools["list_reminders"]({}))
    assert "10 menit lagi meeting" in listing and "14.50" in listing


async def test_bad_input_returns_tool_error(tools):
    res = await tools["add_reminder"]({"message": "x", "remind_at": "2026-11-20T10:00"})
    assert res["is_error"] and "past" in text(res)
    res = await tools["complete_task"]({"task_id": 999})
    assert res["is_error"] and "not found" in text(res)
    res = await tools["add_reminder"]({"message": "x", "remind_at": "besok", })
    assert res["is_error"]


async def test_delete_requires_confirmation_in_a_later_turn(tools, repo, confirm):
    t = repo.add_task("tugas lama")
    confirm.begin_turn()
    preview = await tools["delete_task"]({"task_id": t.id})
    assert "NOT deleted" in text(preview)
    cid = text(preview).split("confirmation_id=")[1].rstrip(".")

    # Same turn: Claude cannot confirm on its own.
    res = await tools["delete_task"]({"task_id": t.id, "confirmation_id": cid})
    assert res["is_error"]
    assert repo.get_task(t.id)

    # User replies "iya" -> new turn -> now it works.
    confirm.begin_turn()
    res = await tools["delete_task"]({"task_id": t.id, "confirmation_id": cid})
    assert "Deleted" in text(res)
    assert repo.list_tasks("all") == []


async def test_confirmation_cannot_be_reused_for_other_item(tools, repo, confirm):
    a, b = repo.add_task("a"), repo.add_task("b")
    confirm.begin_turn()
    cid = text(await tools["delete_task"]({"task_id": a.id})).split("confirmation_id=")[1].rstrip(".")
    confirm.begin_turn()
    res = await tools["delete_task"]({"task_id": b.id, "confirmation_id": cid})
    assert res["is_error"]


def test_confirmation_expires(confirm):
    confirm.begin_turn()
    cid = confirm.issue("delete_task", 1)
    for _ in range(4):
        confirm.begin_turn()
    with pytest.raises(ConfirmationError):
        confirm.consume(cid, "delete_task", 1)


async def test_snooze_defaults_to_last_fired(tools, repo, clock):
    r = repo.add_reminder("bayar listrik", at(27, 10))
    clock.set(at(27, 10))
    repo.mark_fired(r.id)
    res = await tools["snooze_reminder"]({})
    assert "Snoozed" in text(res)
    assert repo.get_reminder(r.id).next_fire_at == at(27, 10, 10)


async def test_briefing(tools, repo, clock):
    repo.add_task("lapor pajak", due_at=at(26, 17))          # overdue
    repo.add_task("meeting klien", due_at=at(27, 15))         # today
    repo.add_reminder("minum obat", at(27, 20), rrule="daily")
    out = text(await tools["get_briefing"]({}))
    assert "TELAT" in out and "lapor pajak" in out
    assert "meeting klien" in out and "minum obat" in out
