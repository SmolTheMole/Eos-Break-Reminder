"""Corner toast (bottom-right of the primary screen), Frosted style.

Used for soft nudges during games and calls, the heads-up when the cursor
countdown is turned off, and short info messages. Click-through and never
focused; shake the mouse to dismiss it.
"""
from __future__ import annotations

import logging
import math
import time
import tkinter as tk
from typing import Callable, List, Optional

from PIL import Image, ImageDraw, ImageFilter

from . import winapi
from .layered import LayeredWindow
from .nudges import ShakeDetector, ease_out, pointer, with_alpha
from .ui_common import SS, accent, pil_font, rgba, ring_layer, rounded_layer

log = logging.getLogger(__name__)
FRAME_MS = 33


def _figure_icon(size: int, color) -> Image.Image:
    big = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    k = size * SS / 24.0
    w = max(1, int(2.2 * k))
    for pts in ([(12, 8), (12, 15)], [(8, 11), (12, 8), (16, 11)], [(9, 21), (12, 15), (15, 21)]):
        d.line([(x * k, y * k) for x, y in pts], fill=color, width=w, joint="curve")
        for x, y in (pts[0], pts[-1]):
            d.ellipse([x * k - w / 2, y * k - w / 2, x * k + w / 2, y * k + w / 2], fill=color)
    r = 2 * k
    d.ellipse([12 * k - r, 4.5 * k - r, 12 * k + r, 4.5 * k + r], outline=color, width=w)
    return big.resize((size, size), Image.LANCZOS)


def _wrap(text: str, font, width: float) -> List[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if font.getlength(trial) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


class Toast:
    def __init__(self, root: tk.Misc, *, title: str, body: str = "", seconds: float = 20,
                 kind: str = "info", countdown_title: Optional[str] = None,
                 on_close: Optional[Callable[[], None]] = None, sensitivity: str = "normal"):
        """countdown_title: e.g. "Break in {s} s" (re-rendered every second, with a ring)."""
        self.root, self.kind, self.on_close = root, kind, on_close
        self.title, self.body = title, body
        self.seconds = max(1.0, seconds)
        self.countdown_title = countdown_title
        self.closed = False
        self.closing_at: Optional[float] = None
        self._job = None
        mons = winapi.monitors()
        self.mon = next((m for m in mons if m.primary), mons[0])
        self.s = self.mon.scale
        self.shake = ShakeDetector(sensitivity, self.s)
        self.win = LayeredWindow(root)
        self._img = None
        self._key = None
        if self.win.failed:
            self.closed = True
            return
        self.t0 = time.monotonic()
        self._frame()

    def _render(self, remaining: float) -> Image.Image:
        s = self.s
        pad = int(28 * s)
        w = int(380 * s)
        icon = int(44 * s)
        tx = int(18 * s) + icon + int(14 * s)
        f_title, f_body = pil_font("semibold", 15 * s), pil_font("regular", 13 * s)
        lines = _wrap(self.body, f_body, w - tx - int(18 * s)) if self.body else []
        line_h = int(18 * s)
        text_h = int(20 * s) + (int(4 * s) + line_h * len(lines) if lines else 0)
        h = max(int(76 * s), text_h + int(32 * s))
        img = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
        sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle([pad, pad + 12 * s, pad + w, pad + h + 12 * s], radius=16 * s,
                                             fill=(10, 14, 20, 72))
        img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(14 * s)))
        img.alpha_composite(rounded_layer((w, h), 16 * s, (27, 32, 39, 250), (45, 53, 63, 255), max(1.0, s)),
                            (pad, pad))
        ix, iy = pad + int(18 * s), pad + (h - icon) // 2
        d = ImageDraw.Draw(img)
        if self.countdown_title:
            img.alpha_composite(ring_layer(icon, remaining / self.seconds, 3.5 * s, rgba(accent(), 255),
                                           (255, 255, 255, 31)), (ix, iy))
            d.text((ix + icon / 2, iy + icon / 2), str(max(0, int(math.ceil(remaining)))),
                   font=pil_font("semibold", 14 * s), fill="#f4f6f8", anchor="mm")
            title = self.countdown_title.format(s=max(0, int(math.ceil(remaining))))
        else:
            tile = rounded_layer((icon, icon), 12 * s, rgba(accent(), 36))
            glyph = _figure_icon(int(22 * s), rgba(accent(), 255))
            tile.alpha_composite(glyph, ((icon - glyph.size[0]) // 2, (icon - glyph.size[1]) // 2))
            img.alpha_composite(tile, (ix, iy))
            title = self.title
        y = pad + (h - text_h) // 2
        d.text((pad + tx, y), title, font=f_title, fill="#f4f6f8", anchor="lt")
        y += int(20 * s) + int(4 * s)
        for ln in lines:
            d.text((pad + tx, y), ln, font=f_body, fill="#b4bec8", anchor="lt")
            y += line_h
        self._pad = pad
        return img

    def _frame(self) -> None:
        if self.closed:
            return
        try:
            now = time.monotonic()
            remaining = self.seconds - (now - self.t0)
            cx, cy = pointer(self.root)
            if self.closing_at is None and (remaining <= 0 or self.shake.feed(cx, now)):
                self.closing_at = now
            key = int(math.ceil(remaining)) if self.countdown_title else 0
            if key != self._key or self._img is None:
                self._img = self._render(max(0.0, remaining))
                self._key = key
            if self.closing_at is not None:
                a = 1 - ease_out((now - self.closing_at) / 0.2)
                if a <= 0:
                    self._finish()
                    return
            else:
                a = ease_out((now - self.t0) / 0.2)
            img = self._img
            x = self.mon.work_left + self.mon.work_width - img.size[0] + self._pad - int(20 * self.s)
            y = self.mon.work_top + self.mon.work_height - img.size[1] + self._pad - int(20 * self.s)
            if self.closing_at is None and a >= 0.999 and getattr(self, "_shown_full", None) == (key, x, y):
                pass  # nothing changed this frame
            else:
                self.win.show(with_alpha(img, a), x, y)
                self._shown_full = (key, x, y) if a >= 0.999 else None
        except Exception:
            log.exception("toast error")
            self._finish()
            return
        self._job = self.root.after(FRAME_MS, self._frame)

    def close(self) -> None:
        if not self.closed and self.closing_at is None:
            self.closing_at = time.monotonic()

    def _finish(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except Exception:
                pass
        self.win.destroy()
        if self.on_close:
            try:
                self.on_close()
            except Exception:
                log.exception("toast on_close failed")
