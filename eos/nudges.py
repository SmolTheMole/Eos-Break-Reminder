"""Cursor nudges: small bubbles that float next to the pointer.

  countdown  "28 s until break" with a shrinking ring; solid orange for the last 5 s
  sit        "20 min since you stood"
  stand      "20 min standing" (standing mode)
  stand_over "45 min standing: switch position or walk"

Both are click-through layered windows (see layered.py), follow the pointer at
~60 fps, and disappear with a little poof when you shake the mouse.
"""
from __future__ import annotations

import logging
import math
import time
import tkinter as tk
from typing import Callable, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter

from . import winapi
from .layered import LayeredWindow
from .ui_common import (GLASS, GLASS_BORDER, ON_ACCENT, SS, accent, pil_font, rgba, ring_layer,
                        rounded_layer)

log = logging.getLogger(__name__)

FRAME_MS = 16
SENSITIVITY = {  # (min travel per swing in unscaled px, swings needed)
    "gentle": (18, 3),
    "normal": (28, 4),
    "firm": (44, 5),
}


def ease_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def with_alpha(img: Image.Image, factor: float) -> Image.Image:
    if factor >= 0.999:
        return img
    out = img.copy()
    out.putalpha(out.getchannel("A").point(lambda a: int(a * max(0.0, factor))))
    return out


def pointer(root: tk.Misc) -> Tuple[int, int]:
    pos = winapi.cursor_pos()
    if pos is None:
        try:
            return root.winfo_pointerxy()
        except Exception:
            return (0, 0)
    return pos


# ---------------------------------------------------------------- shake
class ShakeDetector:
    """Counts quick left-right direction changes of the pointer."""

    def __init__(self, sensitivity: str = "normal", scale: float = 1.0):
        travel, swings = SENSITIVITY.get(sensitivity, SENSITIVITY["normal"])
        self.travel = travel * scale
        self.swings = swings
        self.last_x: Optional[float] = None
        self.dir = 0
        self.anchor = 0.0
        self.turns: list = []
        self.last_turn = 0.0

    def feed(self, x: float, now: float) -> bool:
        """Returns True when a shake is complete."""
        if self.last_x is None:
            self.last_x, self.anchor = x, x
            return False
        dx = x - self.last_x
        self.last_x = x
        if abs(dx) < 1:
            return False
        d = 1 if dx > 0 else -1
        if self.dir == 0:
            self.dir, self.anchor = d, x
            return False
        if d != self.dir:
            if abs(x - self.anchor) >= self.travel:
                self.turns = [t for t in self.turns if now - t < 0.9]
                self.turns.append(now)
                self.last_turn = now
            self.dir, self.anchor = d, x
            if len(self.turns) >= self.swings:
                self.turns = []
                return True
        return False

    def wobbling(self, now: float) -> bool:
        return now - self.last_turn < 0.45


# --------------------------------------------------------------- drawing
def _seated_icon(size: int, color) -> Image.Image:
    """Stroke icon of a seated person, drawn at 3x and downsampled."""
    big = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    k = size * SS / 24.0
    w = max(1, int(2.2 * k))

    def P(x, y):
        return (x * k, y * k)
    for pts in ([(9, 7), (9, 13), (15, 13), (16, 20)], [(9, 13), (6, 20)], [(5, 13), (4, 13)]):
        d.line([P(*p) for p in pts], fill=color, width=w, joint="curve")
        for p in (pts[0], pts[-1]):
            x, y = P(*p)
            d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=color)
    cx, cy = P(9, 4)
    r = 2 * k
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=w)
    return big.resize((size, size), Image.LANCZOS)


def _standing_icon(size: int, color) -> Image.Image:
    """Stroke icon of a standing person, to match the seated one."""
    big = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    k = size * SS / 24.0
    w = max(1, int(2.2 * k))
    for pts in ([(12, 8), (12, 14)], [(8, 13), (12, 8), (16, 13)], [(9, 22), (12, 14), (15, 22)]):
        d.line([(x * k, y * k) for x, y in pts], fill=color, width=w, joint="curve")
        for x, y in (pts[0], pts[-1]):
            d.ellipse([x * k - w / 2, y * k - w / 2, x * k + w / 2, y * k + w / 2], fill=color)
    r = 2 * k
    d.ellipse([12 * k - r, 4 * k - r, 12 * k + r, 4 * k + r], outline=color, width=w)
    return big.resize((size, size), Image.LANCZOS)


class BubbleRenderer:
    """Draws the nudge bubble (with its shadow) for a given screen scale."""

    def __init__(self, scale: float):
        self.s = scale
        self.pad = int(30 * scale)
        self._bg_cache: dict = {}
        self._icon_cache: dict = {}
        self.f_main = pil_font("semibold", 14 * scale)
        self.f_sub = pil_font("regular", 12 * scale)
        self.f_sub_bold = pil_font("medium", 12 * scale)

    def _background(self, w: int, h: int, urgent: bool) -> Image.Image:
        key = (w, h, urgent, accent())
        if key not in self._bg_cache:
            s, pad = self.s, self.pad
            canvas = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
            shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            ImageDraw.Draw(shadow).rounded_rectangle(
                [pad, pad + 10 * s, pad + w, pad + h + 10 * s], radius=14 * s, fill=(10, 14, 20, 72))
            canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(11 * s)))
            fill = rgba(accent(), 255) if urgent else GLASS
            outline = None if urgent else GLASS_BORDER
            canvas.alpha_composite(rounded_layer((w, h), 14 * s, fill, outline, max(1.0, s)), (pad, pad))
            self._bg_cache = {key: canvas}  # sizes rarely change; keep one
        return self._bg_cache[key]

    def render(self, main: str, sub: str, icon: str, frac: float = 1.0, urgent: bool = False) -> Image.Image:
        s, pad = self.s, self.pad
        icon_px = int(26 * s)
        gap = int(10 * s)
        mw = self.f_main.getlength(main)
        f_sub = self.f_sub_bold if urgent else self.f_sub
        sw = f_sub.getlength(sub)
        w = int(6 * s + icon_px + gap + mw + 6 * s + sw + 14 * s)
        h = int(38 * s)
        img = self._background(w, h, urgent).copy()
        ix, iy = pad + int(6 * s), pad + (h - icon_px) // 2
        if icon == "ring":
            color = (36, 23, 10, 255) if urgent else rgba(accent(), 255)
            track = (36, 23, 10, 46) if urgent else (255, 255, 255, 38)
            img.alpha_composite(ring_layer(icon_px, frac, 3 * s, color, track), (ix, iy))
        else:
            key = (icon, icon_px, accent())
            if key not in self._icon_cache:
                tile = rounded_layer((icon_px, icon_px), 8 * s, rgba(accent(), 41))
                draw_glyph = _standing_icon if icon == "stand" else _seated_icon
                glyph = draw_glyph(int(16 * s), rgba(accent(), 255))
                off = (icon_px - glyph.size[0]) // 2
                tile.alpha_composite(glyph, (off, off))
                self._icon_cache = {key: tile}
            img.alpha_composite(self._icon_cache[key], (ix, iy))
        d = ImageDraw.Draw(img)
        cap = -self.f_main.getbbox("8", anchor="ls")[1]
        base = pad + h / 2 + cap / 2
        tx = ix + icon_px + gap
        main_col = ON_ACCENT if urgent else "#f4f6f8"
        sub_col = ON_ACCENT if urgent else "#aab4be"
        d.text((tx, base), main, font=self.f_main, fill=main_col, anchor="ls")
        d.text((tx + mw + 6 * s, base), sub, font=f_sub, fill=sub_col, anchor="ls")
        return img


# Poof particles: (x, y offset from bubble centre, size, travel dx, dy, smoke?)
PARTICLES = [(-13, -2, 24, -34, -26, True), (10, -1, 30, 6, -36, True), (36, 1, 22, 42, -18, True),
             (-4, 7, 26, -28, 24, True), (21, 2, 8, 48, 22, False), (-31, 0, 7, -50, 4, False)]


def poof_frame(bubble: Image.Image, t: float, scale: float) -> Image.Image:
    """One frame of the poof (t = 0..1 over ~550 ms) on a larger transparent canvas."""
    s = scale
    extra = int(60 * s)
    W, H = bubble.size[0] + 2 * extra, bubble.size[1] + 2 * extra
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    e = ease_out(min(1.0, t / 0.55))  # bubble part is quicker
    if e < 1:
        k = 1 + 0.3 * e
        b = bubble.resize((max(1, int(bubble.size[0] * k)), max(1, int(bubble.size[1] * k))), Image.BILINEAR)
        if e > 0.05:
            b = b.filter(ImageFilter.GaussianBlur(6 * s * e))
        b = with_alpha(b, 1 - e)
        out.alpha_composite(b, ((W - b.size[0]) // 2, (H - b.size[1]) // 2))
    layer = Image.new("RGBA", (W * 2, H * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = W, H  # centre at 2x
    p = ease_out(t)
    for ox, oy, size, dx, dy, smoke in PARTICLES:
        if smoke:
            k = 0.4 + 1.2 * p
            a = int(255 * 0.32 * (1 - p) * min(1.0, t * 8))
            col = (40, 46, 56, a)
        else:
            k = 0.6 + 0.4 * (1 - p)
            a = int(255 * (1 - p) * min(1.0, t * 8))
            col = rgba(accent(), a)
        r = size * s * k  # radius at 2x = diameter at 1x
        x = cx + 2 * s * (ox + dx * p)
        y = cy + 2 * s * (oy + dy * p)
        d.ellipse([x - r, y - r, x + r, y + r], fill=col)
    out.alpha_composite(layer.reduce(2))
    return out


# ---------------------------------------------------------- the nudge
class CursorNudge:
    """kind="countdown" (seconds until the break), "sit", "stand" or "stand_over" (minutes so far).
    Call close() to remove."""

    def __init__(self, root: tk.Misc, *, kind: str, seconds: float = 30, minutes: int = 20,
                 duration: Optional[float] = None, sensitivity: str = "normal",
                 on_close: Optional[Callable[[str], None]] = None):
        self.root, self.kind, self.on_close = root, kind, on_close
        self.t0 = time.monotonic()
        self.end_at = self.t0 + seconds
        self.total = max(1.0, seconds)
        self.minutes = minutes
        self.duration = duration
        self.phase = "in"
        self.phase_t = self.t0
        self.closed = False
        self.dismissed = False
        self.sensitivity = sensitivity
        self.win = LayeredWindow(root)
        self.renderer: Optional[BubbleRenderer] = None
        self.scale = 0.0
        self.pos: Optional[Tuple[float, float]] = None
        self.shake: Optional[ShakeDetector] = None
        self._last_key = None
        self._last_img: Optional[Image.Image] = None
        self._poof_base: Optional[Image.Image] = None
        self._job = None
        if self.win.failed:
            log.warning("cursor nudge unavailable (no layered window)")
            self.closed = True
            return
        log.info("cursor nudge: %s", kind)
        self._frame()

    # ------------------------------------------------------------ content
    def _content(self, now: float):
        if self.kind == "countdown":
            rem = max(0.0, self.end_at - now)
            secs = int(math.ceil(rem))
            urgent = secs <= 5
            return (f"{secs} s", "time to stand" if urgent else "until break", "ring",
                    rem / self.total, urgent)
        sub, icon = {"stand": ("standing", "stand"),
                     "stand_over": ("standing: switch position or walk", "stand"),
                     }.get(self.kind, ("since you stood", "sit"))
        return (f"{self.minutes} min", sub, icon, 1.0, False)

    def _ensure_scale(self, mon: winapi.Monitor) -> None:
        s = mon.scale
        if abs(s - self.scale) > 0.01:
            self.scale = s
            self.renderer = BubbleRenderer(s)
            self.shake = ShakeDetector(self.sensitivity, s)
            self._last_key = None

    # ------------------------------------------------------------- loop
    def _frame(self) -> None:
        if self.closed:
            return
        try:
            self._step()
        except Exception:
            log.exception("cursor nudge error; closing it")
            self._finish("error")
            return
        if not self.closed:
            self._job = self.root.after(FRAME_MS, self._frame)

    def _step(self) -> None:
        now = time.monotonic()
        cx, cy = pointer(self.root)
        mon = winapi.monitor_at(cx, cy)
        self._ensure_scale(mon)
        s, r = self.scale, self.renderer

        if self.phase == "poof":
            t = (now - self.phase_t) / 0.55
            if t >= 1:
                self.win.hide()
                self._finish("dismissed")
                return
            img = poof_frame(self._poof_base, t, s)
            bx, by = self.pos
            ox = (img.size[0] - self._poof_base.size[0]) // 2
            oy = (img.size[1] - self._poof_base.size[1]) // 2
            self.win.show(img, int(bx - ox), int(by - oy))
            return

        if self.duration is not None and self.phase in ("in", "shown") and now - self.t0 > self.duration:
            self.phase, self.phase_t = "out", now
        if self.shake.feed(cx, now) and self.phase in ("in", "shown"):
            log.info("nudge shaken away")
            self.dismissed = True
            self.phase, self.phase_t = "poof", now
            self._poof_base = self._last_img
            return

        main, sub, icon, frac, urgent = self._content(now)
        key = (main, sub, icon, round(frac * 240), urgent, s)
        if key != self._last_key or self._last_img is None:
            self._last_img = r.render(main, sub, icon, frac, urgent)
            self._last_key = key
        img = self._last_img

        # where: below-right of the pointer, flipped near screen edges
        pad = r.pad
        bw, bh = img.size[0] - 2 * pad, img.size[1] - 2 * pad
        tx, ty = cx + 18 * s, cy + 22 * s
        if tx + bw > mon.left + mon.width - 8 * s:
            tx = cx - 12 * s - bw
        if ty + bh > mon.top + mon.height - 8 * s:
            ty = cy - 14 * s - bh
        tx, ty = tx - pad, ty - pad
        if self.pos is None:
            self.pos = (tx, ty)
        else:
            self.pos = (self.pos[0] + (tx - self.pos[0]) * 0.55, self.pos[1] + (ty - self.pos[1]) * 0.55)

        alpha, grow = 1.0, 1.0
        if self.phase == "in":
            t = (now - self.phase_t) / 0.16
            if t >= 1:
                self.phase = "shown"
            alpha, grow = ease_out(t), 0.9 + 0.1 * ease_out(t)
        elif self.phase == "out":
            t = (now - self.phase_t) / 0.22
            if t >= 1:
                self.win.hide()
                self._finish("timeout")
                return
            alpha, grow = 1 - ease_out(t), 1 - 0.06 * ease_out(t)
        frame = img
        if self.shake.wobbling(now):
            frame = frame.rotate(6 * math.sin((now - self.shake.last_turn) * 2 * math.pi / 0.22),
                                 resample=Image.BICUBIC)
        if grow < 0.999:
            w, h = frame.size
            small = frame.resize((max(1, int(w * grow)), max(1, int(h * grow))), Image.BILINEAR)
            canvas = Image.new("RGBA", frame.size, (0, 0, 0, 0))
            canvas.alpha_composite(small, ((w - small.size[0]) // 2, (h - small.size[1]) // 2))
            frame = canvas
        self.win.show(with_alpha(frame, alpha), int(self.pos[0]), int(self.pos[1]))

    # ----------------------------------------------------------- closing
    def close(self, fade: bool = True) -> None:
        if self.closed:
            return
        if fade and self.phase in ("in", "shown") and self.win.visible:
            self.phase, self.phase_t = "out", time.monotonic()
            return
        self.win.hide()
        self._finish("closed")

    def _finish(self, why: str) -> None:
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
                self.on_close(why)
            except Exception:
                log.exception("nudge on_close failed")
