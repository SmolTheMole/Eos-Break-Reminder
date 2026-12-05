"""Soft chimes, synthesised once into small WAV files (no audio assets needed)."""
from __future__ import annotations

import logging
import math
import struct
import threading
import wave
from pathlib import Path

try:
    import winsound
except ImportError:  # not Windows: chimes are silently skipped
    winsound = None

log = logging.getLogger(__name__)

RATE = 22050
TAIL = 1.4  # seconds each note rings
# (start time s, frequency Hz, relative amplitude)
CHIMES = {
    "warn": [(0.0, 659.25, 1.0)],                                       # E5: "heads up"
    "nudge": [(0.0, 783.99, 1.0), (0.18, 659.25, 0.85)],                # G5 E5: gentle "time to move"
    "end": [(0.0, 523.25, 0.8), (0.15, 659.25, 0.8), (0.30, 783.99, 1.0)],  # C E G: "done"
}
PARTIALS = [(1.0, 1.0, 3.0), (2.0, 0.22, 5.0), (3.0, 0.07, 7.0)]  # (ratio, amp, decay)


def _render(notes) -> list:
    length = max(s for s, _, _ in notes) + TAIL
    out = [0.0] * int(RATE * length)
    n_note = int(RATE * TAIL)
    for start, freq, amp in notes:
        s0 = int(start * RATE)
        for i in range(n_note):
            t = i / RATE
            attack = min(1.0, t / 0.006)
            v = 0.0
            for ratio, pamp, decay in PARTIALS:
                v += pamp * math.exp(-decay * t) * math.sin(2 * math.pi * freq * ratio * t)
            out[s0 + i] += amp * attack * v
    peak = max(abs(x) for x in out) or 1.0
    return [x / peak for x in out]


class Sounds:
    def __init__(self, folder: Path, cfg):
        self.folder = folder
        self.enabled = cfg.chime_enabled
        self.volume = cfg.chime_volume
        self._unit = {}
        self._lock = threading.Lock()
        # Pre-render in the background so the first chime isn't delayed.
        threading.Thread(target=self._prepare_all, daemon=True).start()

    def update(self, cfg) -> None:
        self.enabled = cfg.chime_enabled
        self.volume = cfg.chime_volume

    def _prepare_all(self) -> None:
        try:
            for name in CHIMES:
                self._file(name, self.volume)
        except Exception:
            log.exception("could not prepare chimes")

    def _file(self, name: str, volume: int) -> Path:
        path = self.folder / f"{name}_{volume}.wav"
        if path.exists():
            return path
        with self._lock:
            if name not in self._unit:
                self._unit[name] = _render(CHIMES[name])
            unit = self._unit[name]
        # Perceptual-ish curve, peak at 70% of full scale so it's never harsh.
        gain = 0.7 * 32767 * (volume / 100.0) ** 1.6
        frames = struct.pack(f"<{len(unit)}h", *(int(x * gain) for x in unit))
        tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(frames)
        tmp.replace(path)
        return path

    def play(self, name: str, force: bool = False) -> None:
        if not (self.enabled or force) or self.volume <= 0:
            return
        try:
            path = self._file(name, self.volume)
            if winsound is None:
                log.debug("chime %s (no winsound here)", name)
                return
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception:
            log.exception("could not play chime %s", name)
