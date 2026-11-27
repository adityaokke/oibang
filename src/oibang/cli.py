"""Command line entry point: `uv run oibang <command>`."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys

from pydantic import ValidationError

from .config import config_path, load_config
from .logging_setup import setup_logging


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def cmd_set_key(_args) -> int:
    import keyring

    from .brain.client import KEYRING_SERVICE, KEYRING_USER

    key = getpass.getpass("Anthropic API key (input hidden): ").strip()
    if not key:
        print("Nothing entered; unchanged.")
        return 1
    keyring.set_password(KEYRING_SERVICE, KEYRING_USER, key)
    print("Saved to Windows Credential Manager. Set `auth = \"api_key\"` in config.toml to use it.")
    return 0


async def _doctor(cfg, ping: bool) -> int:
    from .app import OibangApp

    ok = True
    print(f"config file : {config_path()} ({'found' if config_path().exists() else 'not found, using defaults'})")
    print(f"data folder : {cfg.data_path}")
    print(f"timezone    : {cfg.timezone}")
    print(f"auth        : {cfg.brain.auth}   model: {cfg.brain.model}   effort: {cfg.brain.effort}")
    if cfg.brain.auth == "subscription" and os.environ.get("ANTHROPIC_API_KEY"):
        print("              note: ANTHROPIC_API_KEY is set in your shell; Oibang ignores it in subscription mode")

    app = OibangApp(cfg)
    try:
        print(f"database    : ok ({len(app.repo.list_tasks('all'))} tasks, "
              f"{len(app.repo.list_reminders())} active reminders)")
        try:
            import sounddevice as sd

            print(f"speakers    : {sd.query_devices(kind='output')['name']}")
            print("sound       : playing alert...", end="", flush=True)
            await app.sound.play("alert")
            print(" done")
        except Exception as e:
            ok = False
            print(f"sound       : FAILED ({e})")
        print("notification: sending a test toast (check the bottom-right corner)")
        await app.toaster.show("Oibang", "Tes notifikasi, bang. Aman!")
        if ping:
            print("claude      : connecting...", end="", flush=True)
            try:
                reply = await app.brain.ask("Tes koneksi. Balas satu kalimat pendek aja, jangan pakai tool.")
                print(f" ok -> {reply}")
            except Exception as e:
                ok = False
                print(f" FAILED ({e})")
            finally:
                await app.brain.close()
        else:
            print("claude      : skipped (add --ping to test the connection; uses a little quota)")
        # keep the loop alive briefly so the toast is delivered
        await asyncio.sleep(1)
    finally:
        app.close()
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    parser = argparse.ArgumentParser(prog="oibang", description="Oibang personal assistant")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("chat", help="text chat with Oibang (default)")
    sub.add_parser("run", help="run reminders in the background without chat")
    d = sub.add_parser("doctor", help="check config, sound, notifications and (optionally) Claude")
    d.add_argument("--ping", action="store_true", help="also send one test message to Claude")
    sub.add_parser("set-key", help="store an Anthropic API key in the OS keyring")
    args = parser.parse_args(argv)
    command = args.command or "chat"

    if command == "set-key":
        return cmd_set_key(args)

    try:
        cfg = load_config()
    except ValidationError as e:
        print(f"config.toml is invalid:\n{e}")
        return 2
    log_file = setup_logging(cfg.data_path, cfg.log_level,
                             console_level="INFO" if command == "run" else "WARNING")

    try:
        if command == "chat":
            asyncio.run(_chat(cfg))
        elif command == "run":
            print(f"Oibang running (reminders only). Log: {log_file}. Ctrl+C to stop.")
            asyncio.run(_headless(cfg))
        elif command == "doctor":
            return asyncio.run(_doctor(cfg, args.ping))
    except KeyboardInterrupt:
        print("\nDadah, bang!")
    return 0


async def _chat(cfg) -> None:
    from .app import run_chat

    await run_chat(cfg)


async def _headless(cfg) -> None:
    from .app import run_headless

    await run_headless(cfg)


if __name__ == "__main__":
    sys.exit(main())
