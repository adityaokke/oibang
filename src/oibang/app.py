"""Builds all the pieces and wires them together on one asyncio loop."""

from __future__ import annotations

import asyncio
import logging
import sys
from datetime import timedelta

from .brain.client import Brain, BrainError
from .brain.confirm import ConfirmationStore
from .brain.tools import build_server, build_tools, tool_names
from .clock import Clock
from .config import AppConfig
from .notify.announcer import Announcer
from .notify.sound import SoundPlayer
from .notify.toast import Toaster
from .scheduler.scheduler import ReminderScheduler
from .tasks import db
from .tasks.repository import Repository

log = logging.getLogger(__name__)

HELP = """Perintah:
  /tugas      daftar tugas yang belum selesai
  /pengingat  daftar pengingat aktif
  /baru       mulai obrolan baru (data tetap aman)
  /keluar     keluar (atau Ctrl+C)
Selain itu, ketik apa aja ke Oibang."""


class OibangApp:
    def __init__(self, cfg: AppConfig, echo=None):
        self.cfg = cfg
        self.clock = Clock(cfg.tz)
        self.conn = db.connect(cfg.db_path)
        self.repo = Repository(self.conn, self.clock)
        self.confirm = ConfirmationStore()
        tools = build_tools(self.repo, self.clock, self.confirm, cfg.reminders.snooze_minutes)
        self.brain = Brain(cfg, self.clock, self.repo, self.confirm, build_server(tools), tool_names(tools))
        self.sound = SoundPlayer(cfg.notify.volume)
        self.toaster = Toaster()
        self.announcer = Announcer(cfg.notify, cfg.reminders, self.clock, self.repo,
                                   self.toaster, self.sound, echo=echo)
        self.scheduler = ReminderScheduler(self.repo, self.clock, self.announcer.announce,
                                           timedelta(hours=cfg.reminders.missed_grace_hours))

    def close(self) -> None:
        self.conn.close()


def _print(text: str = "", end: str = "\n") -> None:
    sys.stdout.write(text + end)
    sys.stdout.flush()


async def run_chat(cfg: AppConfig) -> None:
    """Phase 1: text chat in the terminal + reminders in the background."""

    def echo_reminder(text: str) -> None:
        _print(f"\n  [PENGINGAT] {text}\nkamu> ", end="")

    app = OibangApp(cfg, echo=echo_reminder)
    sched_task = asyncio.create_task(app.scheduler.run(), name="scheduler")
    _print("Oibang siap. Ketik /bantuan buat daftar perintah.")
    _print("Nyambung ke Claude...", end="")
    try:
        await app.brain.start()
        _print(" oke.\n")
    except Exception as e:
        _print(f" gagal: {e}\n(Pengingat tetap jalan. Coba lagi nanti atau cek `oibang doctor`.)\n")
        log.exception("brain start failed")

    try:
        while True:
            try:
                line = (await asyncio.to_thread(input, "kamu> ")).strip()
            except EOFError:
                break
            if not line:
                continue
            cmd = line.lower()
            if cmd in ("/keluar", "/quit", "/exit"):
                break
            if cmd in ("/bantuan", "/help"):
                _print(HELP)
                continue
            if cmd in ("/tugas", "/tasks"):
                tasks = app.repo.list_tasks("open")
                _print("\n".join(
                    f"  #{t.id} {t.title}" + (f"  ({app.clock.human(t.due_at)})" if t.due_at else "")
                    for t in tasks) or "  (kosong)")
                continue
            if cmd in ("/pengingat", "/reminders"):
                rems = app.repo.list_reminders()
                _print("\n".join(
                    f"  #{r.id} {app.clock.human(r.next_fire_at)}  {r.message}" + (f"  [{r.rrule}]" if r.rrule else "")
                    for r in rems) or "  (kosong)")
                continue
            if cmd in ("/baru", "/reset"):
                await app.brain.reset()
                _print("  (obrolan baru dimulai)")
                continue

            _print("oibang> ", end="")
            try:
                reply = await app.brain.ask(line, on_text=lambda t: _print(t, end=""))
                _print("" if reply else "(nggak ada jawaban)")
            except BrainError as e:
                _print(f"\n  [error] {e}")
            except Exception as e:
                log.exception("chat turn failed")
                _print(f"\n  [error] {type(e).__name__}: {e}")
            _print()
    finally:
        sched_task.cancel()
        await app.brain.close()
        app.close()


async def run_headless(cfg: AppConfig) -> None:
    """Reminders only (no chat). Phase 2/3 extend this with voice and the tray icon."""
    app = OibangApp(cfg, echo=lambda t: log.info("announce: %s", t))
    log.info("running headless")
    try:
        await app.scheduler.run()
    finally:
        app.close()
