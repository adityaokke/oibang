"""Native desktop notifications (Windows toast / macOS / Linux) with action buttons."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from desktop_notifier import Button, DesktopNotifier, Icon, Urgency

from ..config import PROJECT_ROOT

log = logging.getLogger(__name__)

ICON = PROJECT_ROOT / "assets" / "icon.png"


class Toaster:
    def __init__(self, app_name: str = "Oibang"):
        icon = Icon(path=ICON) if ICON.exists() else None
        self._notifier = DesktopNotifier(app_name=app_name, **({"app_icon": icon} if icon else {}))
        self._loop: asyncio.AbstractEventLoop | None = None

    async def show(self, title: str, message: str,
                   buttons: list[tuple[str, Callable[[], None]]] | None = None) -> None:
        self._loop = asyncio.get_running_loop()

        def threadsafe(cb: Callable[[], None]) -> Callable[[], None]:
            # Button callbacks may arrive on an OS thread; run them on our loop.
            def run() -> None:
                assert self._loop is not None
                self._loop.call_soon_threadsafe(cb)
            return run

        try:
            await self._notifier.send(
                title=title,
                message=message,
                urgency=Urgency.Critical,
                buttons=[Button(title=label, on_pressed=threadsafe(cb)) for label, cb in buttons or []],
                sound=None,  # we play our own sound
            )
        except Exception:
            log.exception("desktop notification failed")
