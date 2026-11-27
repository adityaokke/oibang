"""Generates the bundled notification sounds (assets/sounds/*.wav).

Run once with: uv run python scripts/make_sounds.py
"""

from pathlib import Path

import numpy as np
import soundfile as sf

SR = 44_100
OUT = Path(__file__).resolve().parents[1] / "assets" / "sounds"


def tone(freq: float, dur: float, vol: float = 0.5, harmonics=(1.0, 0.3, 0.1)) -> np.ndarray:
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    wave = sum(a * np.sin(2 * np.pi * freq * (i + 1) * t) for i, a in enumerate(harmonics))
    env = np.minimum(1, t / 0.01) * np.exp(-t * 5 / dur)  # quick attack, smooth decay
    return (vol * wave * env / sum(harmonics)).astype(np.float32)


def silence(dur: float) -> np.ndarray:
    return np.zeros(int(SR * dur), dtype=np.float32)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    # "listening" chime: short rising two-note blip
    chime = np.concatenate([tone(880, 0.09, 0.45), tone(1318.5, 0.16, 0.45)])
    sf.write(OUT / "chime.wav", chime, SR)
    # reminder alert: two rounds of a three-note bell
    bell = np.concatenate([tone(784, 0.18), tone(988, 0.18), tone(1175, 0.4), silence(0.25)])
    sf.write(OUT / "alert.wav", np.concatenate([bell, bell]), SR)
    print(f"wrote sounds to {OUT}")


if __name__ == "__main__":
    main()
