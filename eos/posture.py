"""Posture reminder: a glowing orb that rises on screen to say "sit tall".

One cycle (about 2.8 s), modelled on the reference recording:
  appear   orb with a chevron pops into a dark socket
  rise     orb shoots up; the socket stretches into a capsule behind it,
           and the chevron morphs into a bar, then into a full up-arrow
  settle   the capsule's tail catches up
  hold     the arrow stays a moment
  exit     the orb sinks into the socket, which shrinks to a dot and vanishes

It's a click-through layered window: it never takes focus or blocks clicks.
"""
from __future__ import annotations

import logging
import time
import tkinter as tk
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageFilter

from . import winapi
from .layered import LayeredWindow
from .nudges import FRAME_MS, ease_in_out, ease_out, pointer
from .ui_common import ON_ACCENT, accent

log = logging.getLogger(__name__)

T_APPEAR, T_RISE0, T_RISE1 = 0.28, 0.50, 1.10
T_TAIL0, T_TAIL1 = 0.70, 1.50
T_EXIT0, T_ORB_OUT, T_HALO0, T_END = 2.05, 2.40, 2.25, 2.80

# Icon keyframes (points relative to the orb centre, in a 56-px orb):
# apex, left arm end, right arm end, stem bottom
K_CHEVRON = [(0, -5), (-9, 4), (9, 4), (0, -5)]
K_BAR = [(0, -9), (0, -9), (0, -9), (0, 9)]
K_ARROW = [(0, -12), (-8, -4), (8, -4), (0, 12)]


def _lerp_pts(a, b, t):
    return [(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t) for (x0, y0), (x1, y1) in zip(a, b)]


def ease_out_back(t: float) -> float:
    t = max(0.0, min(1.0, t))
    c1 = 1.70158
    return 1 + (c1 + 1) * (t - 1) ** 3 + c1 * (t - 1) ** 2


class PostureArrow:
    SS = 2  # draw at 2x, then halve

    def __init__(self, root: tk.Misc, on_done: Optional[Callable[[], None]] = None):
        self.root, self.on_done = root, on_done
        self.closed = False
        self.win = LayeredWindow(root)
        if self.win.failed:
            self.closed = True
            return
        cx, cy = pointer(root)
        mon = winapi.monitor_at(cx, cy)
        s = self.s = mon.scale
        k = self.SS
        self.orb_d = int(56 * s) * k
        self.halo_d = int(76 * s) * k
        self.pad = int(26 * s) * k
        self.rise = int(0.26 * mon.height) * k
        self.W = self.halo_d + 2 * self.pad
        self.H = self.rise + self.halo_d + 2 * self.pad
        x_center = mon.left + mon.width // 2
        start_y = mon.top + int(mon.height * 0.66)
        self.win_x = x_center - self.W // (2 * k)
        self.win_y = start_y - (self.H - self.pad - self.halo_d // 2) // k
        self.y_start = self.H - self.pad - self.halo_d // 2  # in canvas px (2x)
        self.y_end = self.y_start - self.rise
        self._sprites()
        self.t0 = time.monotonic()
        log.info("posture reminder")
        self._job = None
        self._frame()

    def _sprites(self) -> None:
        d = self.orb_d
        a = accent()
        light = tuple(min(255, int(c + (255 - c) * 0.22)) for c in a)
        deep = (int(a[0] * 0.95), int(a[1] * 0.68), int(a[2] * 0.52))  # warmer, deeper bottom-right
        grad = Image.new("RGBA", (d, d))
        gd = ImageDraw.Draw(grad)
        for i in range(2 * d):  # diagonal gradient, light top-left to deep bottom-right
            t = i / (2 * d - 1)
            col = tuple(int(light[j] + (deep[j] - light[j]) * t) for j in range(3)) + (255,)
            gd.line([(i, 0), (0, i)], fill=col, width=2)
        mask = Image.new("L", (d, d), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, d - 1, d - 1], fill=255)
        self.orb = Image.new("RGBA", (d, d), (0, 0, 0, 0))
        self.orb.paste(grad, (0, 0), mask)
        g = d + 2 * self.pad  # soft glow behind the orb
        glow = Image.new("RGBA", (g, g), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse([self.pad, self.pad, self.pad + d, self.pad + d], fill=a + (150,))
        self.glow = glow.filter(ImageFilter.GaussianBlur(self.pad * 0.45))

    # ------------------------------------------------------------- drawing
    def _draw(self, t: float) -> Image.Image:
        k, s = self.SS, self.s
        img = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        cx = self.W // 2
        head = self.y_start + (self.y_end - self.y_start) * ease_out((t - T_RISE0) / (T_RISE1 - T_RISE0))
        tail = self.y_start + (self.y_end - self.y_start) * ease_in_out((t - T_TAIL0) / (T_TAIL1 - T_TAIL0))

        appear = ease_out_back(t / T_APPEAR)
        a_in = min(1.0, t / (T_APPEAR * 0.7))
        halo_k = appear
        if t > T_HALO0:
            halo_k = max(0.0, 1 - ease_in_out((t - T_HALO0) / (T_END - 0.1 - T_HALO0)) * 0.94)
        halo_a = a_in * (1.0 if t < T_END - 0.15 else max(0.0, (T_END - t) / 0.15))

        # socket / capsule
        hr = self.halo_d / 2 * halo_k
        if hr > 0.5 and halo_a > 0:
            top, bottom = head - hr, tail + hr
            d.rounded_rectangle([cx - hr - 2 * k, top - 2 * k, cx + hr + 2 * k, bottom + 2 * k],
                                radius=hr + 2 * k, fill=(10, 14, 20, int(40 * halo_a)))
            d.rounded_rectangle([cx - hr, top, cx + hr, bottom], radius=hr,
                                fill=(22, 27, 34, int(150 * halo_a)), outline=(255, 255, 255, int(28 * halo_a)),
                                width=max(1, int(1 * s * k)))

        # orb
        orb_k = appear
        orb_a = a_in
        if t > T_EXIT0:
            e = ease_in_out((t - T_EXIT0) / (T_ORB_OUT - T_EXIT0))
            orb_k, orb_a = 1 - 0.65 * e, 1 - e
        if orb_a > 0.01 and orb_k > 0.05:
            size = max(2, int(self.orb_d * orb_k))
            glow = self.glow.resize((max(2, int(self.glow.size[0] * orb_k)),) * 2, Image.BILINEAR)
            glow = _fade(glow, orb_a)
            img.alpha_composite(glow, (int(cx - glow.size[0] / 2), int(head - glow.size[1] / 2)))
            orb = _fade(self.orb.resize((size, size), Image.BILINEAR), orb_a)
            img.alpha_composite(orb, (int(cx - size / 2), int(head - size / 2)))

            # icon: chevron -> bar -> arrow during the rise
            p = max(0.0, min(1.0, (t - T_RISE0) / (T_RISE1 + 0.05 - T_RISE0)))
            pts = _lerp_pts(K_CHEVRON, K_BAR, p / 0.5) if p < 0.5 else _lerp_pts(K_BAR, K_ARROW, (p - 0.5) / 0.5)
            u = self.orb_d / 56.0 * orb_k
            pts = [(cx + x * u, head + y * u) for x, y in pts]
            col = tuple(int(c) for c in _hex(ON_ACCENT)) + (int(255 * orb_a),)
            lw = max(2, int(3.4 * u))
            apex, left, right, bottom = pts
            for a, b in ((apex, left), (apex, right), (apex, bottom)):
                if abs(a[0] - b[0]) + abs(a[1] - b[1]) > 0.5:
                    d.line([a, b], fill=col, width=lw)
                for x, y in (a, b):
                    d.ellipse([x - lw / 2, y - lw / 2, x + lw / 2, y + lw / 2], fill=col)
        return img.reduce(k)

    # ---------------------------------------------------------------- loop
    def _frame(self) -> None:
        if self.closed:
            return
        t = time.monotonic() - self.t0
        if t >= T_END:
            self.close()
            return
        try:
            self.win.show(self._draw(t), self.win_x, self.win_y)
        except Exception:
            log.exception("posture animation error")
            self.close()
            return
        self._job = self.root.after(FRAME_MS, self._frame)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except Exception:
                pass
        self.win.destroy()
        if self.on_done:
            try:
                self.on_done()
            except Exception:
                log.exception("posture on_done failed")


def _fade(img: Image.Image, a: float) -> Image.Image:
    if a >= 0.999:
        return img
    out = img.copy()
    out.putalpha(out.getchannel("A").point(lambda v: int(v * max(0.0, a))))
    return out


def _hex(h: str):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
