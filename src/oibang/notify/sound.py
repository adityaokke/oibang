"""Plays short WAV sounds through the default output device."""

from __future__ import annotations

import asyncio
import logging
import threading
from pathlib import Path

import numpy as np

from ..config import PROJECT_ROOT

log = logging.getLogger(__name__)

SOUNDS_DIR = PROJECT_ROOT / "assets" / "sounds"


class SoundPlayer:
    def __init__(self, volume: float = 0.8, sounds_dir: Path = SOUNDS_DIR):
        self.volume = volume
        self.sounds_dir = sounds_dir
        self._cache: dict[str, tuple[np.ndarray, int]] = {}
        self._lock = threading.Lock()  # one sound at a time

    def _load(self, name: str) -> tuple[np.ndarray, int]:
        if name not in self._cache:
            import soundfile as sf

            data, sr = sf.read(self.sounds_dir / f"{name}.wav", dtype="float32")
            self._cache[name] = (data, sr)
        return self._cache[name]

    def play_blocking(self, name: str) -> None:
        import sounddevice as sd

        data, sr = self._load(name)
        with self._lock:
            sd.play(data * self.volume, sr)
            sd.wait()

    async def play(self, name: str) -> None:
        try:
            await asyncio.to_thread(self.play_blocking, name)
        except Exception:
            log.exception("could not play sound %r", name)
