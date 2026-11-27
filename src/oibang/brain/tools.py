"""The tools Claude can call. They run in-process against the repository."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server, tool

from ..clock import Clock
from ..tasks import recurrence
from ..tasks.briefing import build_briefing
from ..tasks.repository import NotFound, Reminder, Repository, Task
from .confirm import ConfirmationError, ConfirmationStore

log = logging.getLogger(__name__)

SERVER_NAME = "oibang"

_DT = "Local date-time, ISO 8601 without timezone, e.g. 2026-11-27T15:00"
_REPEAT = (
    "Optional repeat rule: daily, weekdays, weekends, weekly, monthly, yearly, "
    "or an RFC 5545 RRULE without DTSTART (e.g. FREQ=WEEKLY;BYDAY=MO,WE). Omit for one-time."
)


def _obj(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required or [], "additionalProperties": False}


def _ok(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def _err(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": f"ERROR: {text}"}], "is_error": True}


def build_tools(repo: Repository, clock: Clock, confirm: ConfirmationStore,
                snooze_default: int = 10) -> list[SdkMcpTool]:
    def fmt_task(t: Task) -> str:
        due = f", deadline {clock.human(t.due_at)}" if t.due_at else ""
        notes = f", catatan: {t.notes}" if t.notes else ""
        return f"task #{t.id} [{t.status}] {t.title}{due}{notes}"

    def fmt_rem(r: Reminder) -> str:
        when = clock.human(r.next_fire_at) if r.next_fire_at else "-"
        task = f", task #{r.task_id}" if r.task_id else ""
        return f"reminder #{r.id} [{r.status}] {when}: {r.message} ({recurrence.describe(r.rrule)}{task})"

    def guarded(fn: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]):
        async def wrapper(args: dict[str, Any]) -> dict[str, Any]:
            try:
                return await fn(args)
            except (NotFound, ValueError, ConfirmationError) as e:
                return _err(str(e))
            except Exception as e:
                log.exception("tool %s failed", fn.__name__)
                return _err(f"internal error: {e}")
        wrapper.__name__ = fn.__name__
        return wrapper

    def opt_dt(args: dict[str, Any], key: str):
        v = args.get(key)
        return clock.parse_local(v) if v else None

    # --- tasks ---------------------------------------------------------------
    @tool("add_task", "Create a to-do task, optionally with a deadline.", _obj({
        "title": {"type": "string", "description": "Short task title"},
        "due_at": {"type": "string", "description": f"Optional deadline. {_DT}"},
        "notes": {"type": "string"},
    }, ["title"]))
    @guarded
    async def add_task(args):
        t = repo.add_task(args["title"], opt_dt(args, "due_at"), args.get("notes"))
        return _ok(f"Created {fmt_task(t)}")

    @tool("list_tasks", "List tasks. Default: open tasks.", _obj({
        "status": {"type": "string", "enum": ["open", "done", "all"]},
        "due_before": {"type": "string", "description": f"Only tasks due before this time. {_DT}"},
    }))
    @guarded
    async def list_tasks(args):
        tasks = repo.list_tasks(args.get("status", "open"), opt_dt(args, "due_before"))
        return _ok("\n".join(fmt_task(t) for t in tasks) if tasks else "No tasks.")

    @tool("complete_task", "Mark a task as done (also finishes its linked reminders).",
          _obj({"task_id": {"type": "integer"}}, ["task_id"]))
    @guarded
    async def complete_task(args):
        t, linked = repo.complete_task(args["task_id"])
        extra = f" Also stopped {len(linked)} linked reminder(s)." if linked else ""
        return _ok(f"Done: {fmt_task(t)}.{extra}")

    @tool("update_task", "Edit or reschedule a task. Only given fields change.", _obj({
        "task_id": {"type": "integer"},
        "title": {"type": "string"},
        "due_at": {"type": "string", "description": f"New deadline. {_DT}"},
        "clear_due": {"type": "boolean", "description": "Remove the deadline"},
        "notes": {"type": "string"},
        "reopen": {"type": "boolean", "description": "Mark a done task as open again"},
    }, ["task_id"]))
    @guarded
    async def update_task(args):
        tid = args["task_id"]
        if args.get("reopen"):
            repo.reopen_task(tid)
        t = repo.update_task(tid, title=args.get("title"), notes=args.get("notes"),
                             due_at=opt_dt(args, "due_at"), clear_due=bool(args.get("clear_due")))
        return _ok(f"Updated {fmt_task(t)}")

    @tool("delete_task",
          "Permanently delete a task (and cancel its reminders). Two steps: call WITHOUT confirmation_id "
          "first, ask the user, then call again WITH the confirmation_id only after the user agrees.",
          _obj({"task_id": {"type": "integer"}, "confirmation_id": {"type": "string"}}, ["task_id"]))
    @guarded
    async def delete_task(args):
        tid = args["task_id"]
        t = repo.get_task(tid)
        cid = args.get("confirmation_id")
        if not cid:
            new = confirm.issue("delete_task", tid)
            return _ok(f"NOT deleted yet. Ask the user to confirm deleting {fmt_task(t)}. "
                       f"If they agree in their next message, call delete_task again with confirmation_id={new}.")
        confirm.consume(cid, "delete_task", tid)
        repo.delete_task(tid)
        return _ok(f"Deleted task #{tid} ({t.title}).")

    # --- reminders -----------------------------------------------------------
    @tool("add_reminder", "Schedule a reminder that rings with a notification, sound and voice.", _obj({
        "message": {"type": "string",
                    "description": "What Oibang will say when it rings, without 'Bang,' prefix"},
        "remind_at": {"type": "string", "description": f"When it rings (first time if repeating). {_DT}"},
        "repeat": {"type": "string", "description": _REPEAT},
        "task_id": {"type": "integer", "description": "Optional linked task"},
    }, ["message", "remind_at"]))
    @guarded
    async def add_reminder(args):
        r = repo.add_reminder(args["message"], clock.parse_local(args["remind_at"]),
                              args.get("repeat"), args.get("task_id"))
        return _ok(f"Scheduled {fmt_rem(r)}")

    @tool("list_reminders", "List upcoming active reminders.", _obj({
        "include_inactive": {"type": "boolean", "description": "Also show finished/cancelled ones"},
    }))
    @guarded
    async def list_reminders(args):
        rems = repo.list_reminders(bool(args.get("include_inactive")))
        return _ok("\n".join(fmt_rem(r) for r in rems[:30]) if rems else "No reminders.")

    @tool("update_reminder", "Reschedule or edit a reminder. Only given fields change.", _obj({
        "reminder_id": {"type": "integer"},
        "message": {"type": "string"},
        "remind_at": {"type": "string", "description": f"New time. {_DT}"},
        "repeat": {"type": "string", "description": _REPEAT},
        "clear_repeat": {"type": "boolean", "description": "Make it one-time"},
    }, ["reminder_id"]))
    @guarded
    async def update_reminder(args):
        r = repo.update_reminder(args["reminder_id"], message=args.get("message"),
                                 fire_at=opt_dt(args, "remind_at"), rrule=args.get("repeat"),
                                 clear_repeat=bool(args.get("clear_repeat")))
        return _ok(f"Updated {fmt_rem(r)}")

    @tool("snooze_reminder",
          "Snooze a reminder so it rings again later. Without reminder_id, snoozes the one that rang last.",
          _obj({"reminder_id": {"type": "integer"},
                "minutes": {"type": "integer", "description": f"Default {snooze_default}"}}))
    @guarded
    async def snooze_reminder(args):
        rid = args.get("reminder_id")
        if rid is None:
            last = repo.last_fired(within=timedelta(hours=12))
            if last is None:
                return _err("no reminder rang recently; ask which reminder to snooze")
            rid = last.id
        r = repo.snooze(rid, int(args.get("minutes") or snooze_default))
        return _ok(f"Snoozed. {fmt_rem(r)} (snoozed {r.snooze_count}x)")

    @tool("delete_reminder",
          "Cancel/delete a reminder. Two steps: call WITHOUT confirmation_id first, ask the user, then call "
          "again WITH the confirmation_id only after the user agrees.",
          _obj({"reminder_id": {"type": "integer"}, "confirmation_id": {"type": "string"}}, ["reminder_id"]))
    @guarded
    async def delete_reminder(args):
        rid = args["reminder_id"]
        r = repo.get_reminder(rid)
        cid = args.get("confirmation_id")
        if not cid:
            new = confirm.issue("delete_reminder", rid)
            return _ok(f"NOT deleted yet. Ask the user to confirm deleting {fmt_rem(r)}. "
                       f"If they agree in their next message, call delete_reminder again with confirmation_id={new}.")
        confirm.consume(cid, "delete_reminder", rid)
        repo.cancel_reminder(rid)
        return _ok(f"Deleted reminder #{rid} ({r.message}).")

    @tool("get_briefing", "Today's overview: overdue tasks, today's tasks and reminders, tomorrow.", _obj({}))
    @guarded
    async def get_briefing(args):
        return _ok(build_briefing(repo, clock))

    return [add_task, list_tasks, complete_task, update_task, delete_task,
            add_reminder, list_reminders, update_reminder, snooze_reminder, delete_reminder, get_briefing]


def build_server(tools: list[SdkMcpTool]):
    return create_sdk_mcp_server(name=SERVER_NAME, version="1.0.0", tools=tools)


def tool_names(tools: list[SdkMcpTool]) -> list[str]:
    return [f"mcp__{SERVER_NAME}__{t.name}" for t in tools]
