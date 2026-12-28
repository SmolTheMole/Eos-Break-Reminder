"""The full-screen break screen: one window per monitor over a blurred screenshot.

Safety layers (any one of them gets you out):
  * press Esc 3 times quickly (polled with GetAsyncKeyState, works even without focus)
  * automatic dismissal at break length + 60 s
  * any error while building or running it destroys every window
  * the watchdog thread kills and restarts the app if the UI thread hangs
  * all windows belong to this process, so if it dies they disappear
"""
from __future__ import annotations

import logging
import time
import tkinter as tk
from typing import Callable, List, Optional

from PIL import Image, ImageEnhance, ImageFilter, ImageTk

from . import winapi
from PIL import ImageDraw

from .ui_common import (TEXT, TEXT_DIM, TEXT_FAINT, TEXT_MUTED, PillRenderer, accent, composite, fmt_clock,
                        fmt_short, font, pil_font, rgba, ring, rounded_layer)

log = logging.getLogger(__name__)

ESC_TAPS = 3
ESC_GAP_S = 0.6       # longest pause between two presses
ESC_POLL_MS = 15      # a quick press lasts 40 ms or more
SKIP_HOLD_S = 3.0
FADE_MS = 350
FOOT = "Press Esc 3 times quickly to close"
BG_HEX = "#10141b"


class TapCounter:
    """Counts quick presses of a key. Holding it down is one press, however long."""

    def __init__(self, taps: int = ESC_TAPS, gap_s: float = ESC_GAP_S, down: bool = False):
        self.taps, self.gap_s, self.down = taps, gap_s, down
        self.count = 0
        self.last = float("-inf")

    def feed(self, down: bool, now: float) -> bool:
        """Call often with the key's state. True once the last press of the series starts."""
        if now - self.last > self.gap_s:
            self.count = 0
        pressed = down and not self.down
        self.down = down
        if pressed and now - self.last > 0.05:  # faster than that is the same press reported twice
            self.count += 1
            self.last = now
        return self.count >= self.taps


def grab_screenshot() -> Optional[Image.Image]:
    try:
        from PIL import ImageGrab
        if winapi.IS_WINDOWS:
            return ImageGrab.grab(all_screens=True)
        return ImageGrab.grab()
    except Exception:
        log.warning("screenshot failed; using a plain background", exc_info=True)
        return None


def make_background(patch: Optional[Image.Image], w: int, h: int) -> Image.Image:
    """Heavily blurred, darkened copy of what was on this monitor."""
    if patch is None:
        base = Image.new("RGB", (w, h), (22, 28, 36))
    else:
        # Blur at 1/10 size (fast even at 4K), then scale back up smoothly.
        small = patch.convert("RGB").resize((max(1, w // 10), max(1, h // 10)), Image.BILINEAR)
        small = ImageEnhance.Brightness(small.filter(ImageFilter.GaussianBlur(3))).enhance(0.72)
        base = small.resize((w, h), Image.BICUBIC)
    return Image.blend(base, Image.new("RGB", (w, h), (12, 16, 22)), 0.55)


def split_prompt(prompt: str):
    if "|" in prompt:
        a, b = prompt.split("|", 1)
        return a.strip(), b.strip()
    return prompt.strip(), ""


class _Pill:
    def __init__(self, view: "_View", tag: str, x: int, y: int, w: int, h: int, label: str,
                 style: str, enabled: bool = True):
        self.v, self.tag, self.enabled = view, tag, enabled
        c, s = view.c, view.s
        self.r = PillRenderer(view.bg.crop((x, y, x + w, y + h)), radius=h / 2, outline_w=max(1.0, s))
        if style == "primary":   # Frosted: filled glass
            self.fill, self.hover_fill = (255, 255, 255, 36), (255, 255, 255, 60)
        else:                    # Frosted: outline only
            self.fill, self.hover_fill = (255, 255, 255, 0), (255, 255, 255, 22)
        self.outline = (255, 255, 255, 46 if enabled else 18)
        if not enabled:
            self.fill = (255, 255, 255, 8)
        self.ph_normal = ImageTk.PhotoImage(self.r.render(self.fill, self.outline))
        self.ph_hover = ImageTk.PhotoImage(self.r.render(self.hover_fill, self.outline))
        self.ph_prog = None
        self.img_id = c.create_image(x, y, image=self.ph_normal, anchor="nw", tags=(tag,))
        self.text_id = c.create_text(x + w / 2, y + h / 2, text=label, tags=(tag,),
                                     fill=(TEXT if style == "primary" else "#d7dde3") if enabled else TEXT_FAINT,
                                     font=font(view.c, "medium", 15 * s))
        if enabled:
            c.tag_bind(tag, "<Enter>", lambda e: self.hover(True))
            c.tag_bind(tag, "<Leave>", lambda e: self.hover(False))

    def hover(self, on: bool) -> None:
        if self.v.ov.hold_view is self.v and self.tag == "skip":
            return
        self.v.c.itemconfigure(self.img_id, image=self.ph_hover if on else self.ph_normal)
        self.v.c.configure(cursor="hand2" if on else "arrow")

    def progress(self, p: float) -> None:
        self.ph_prog = ImageTk.PhotoImage(self.r.render(self.hover_fill, self.outline, p, rgba(accent(), 150)))
        self.v.c.itemconfigure(self.img_id, image=self.ph_prog)

    def reset(self, label: str) -> None:
        self.v.c.itemconfigure(self.img_id, image=self.ph_normal)
        self.v.c.itemconfigure(self.text_id, text=label)

    def label(self, text: str) -> None:
        self.v.c.itemconfigure(self.text_id, text=text)


class _View:
    """The break screen on one monitor."""

    def __init__(self, ov: "BreakOverlay", mon: winapi.Monitor, patch, title: str, detail: str):
        self.ov, self.mon = ov, mon
        w, h = mon.width, mon.height
        s = self.s = max(mon.scale, h / 1600.0)  # stay readable on a 4K screen at 100 %

        # Frosted card (design A): 560 wide, radius 28, glass fill with a hairline border
        bg = make_background(patch, w, h)
        pw, ph = int(min(560 * s, w * 0.92)), int(518 * s)
        px, py = (w - pw) // 2, max(int(16 * s), (h - ph) // 2)
        bg = composite(bg, rounded_layer((pw, ph), 28 * s, (255, 255, 255, 18), (255, 255, 255, 33), max(1.0, s)),
                       (px, py))
        # letter-spaced eyebrow, drawn into the background (Tk can't track letters)
        d = ImageDraw.Draw(bg)
        ef = pil_font("semibold", 12 * s)
        label = "TIME TO MOVE"
        track = 0.18 * 12 * s
        tw = sum(ef.getlength(ch) for ch in label) + track * (len(label) - 1)
        x = (w - tw) / 2
        for ch in label:
            d.text((x, py + 40 * s), ch, font=ef, fill=accent(), anchor="lt")
            x += ef.getlength(ch) + track
        self.bg = bg

        top = self.top = tk.Toplevel(ov.root)
        top.withdraw()
        top.overrideredirect(True)
        top.configure(bg=BG_HEX)
        top.geometry(f"{w}x{h}+{mon.left}+{mon.top}")
        top.attributes("-alpha", 0.0)
        top.attributes("-topmost", True)
        c = self.c = tk.Canvas(top, width=w, height=h, highlightthickness=0, bd=0, bg=BG_HEX)
        c.pack(fill="both", expand=True)
        self.ph_bg = ImageTk.PhotoImage(bg)
        c.create_image(0, 0, image=self.ph_bg, anchor="nw")

        cx = w / 2
        dr = int(236 * s)
        rx, ry = int(cx - dr / 2), int(py + 77 * s)
        self.ring_patch = bg.crop((rx, ry, rx + dr, ry + dr))
        self.ring_w = 8 * s
        self.ph_ring = None
        self.ring_id = c.create_image(rx, ry, anchor="nw")
        self._count_text = fmt_clock(ov.break_s)
        self.count_id = c.create_text(cx, ry + dr / 2 - 9 * s, text=self._count_text, fill=TEXT,
                                      font=font(c, "light", 64 * s))
        c.create_text(cx, ry + dr / 2 + 38 * s, text="remaining", fill=TEXT_MUTED, font=font(c, "regular", 13 * s))
        self._last_frac = None
        self.update_ring(1.0)

        wrap = pw - 88 * s
        self.title_id = c.create_text(cx, ry + dr + 22 * s, text=title, fill=TEXT, anchor="n", width=wrap,
                                      justify="center", font=font(c, "semibold", 30 * s))
        tb = c.bbox(self.title_id)
        self.detail_id = c.create_text(cx, (tb[3] if tb else ry + dr + 58 * s) + 8 * s, text=detail, fill=TEXT_DIM,
                                       anchor="n", width=wrap, justify="center", font=font(c, "regular", 17 * s))

        bw, bw2, bh, gap = int(194 * s), int(134 * s), int(50 * s), int(12 * s)
        bx = int(cx - (bw + 2 * bw2 + 2 * gap) / 2)
        by = int(py + ph - bh - 36 * s)
        left = ov.snoozes_left
        snooze_label = (f"Snooze {fmt_short(ov.snooze_s)} · {left} left" if left > 0 else "No snoozes left")
        self.snooze = _Pill(self, "snooze", bx, by, bw, bh, snooze_label, "primary",
                            enabled=left > 0)
        self.stand = _Pill(self, "stand", bx + bw + gap, by, bw2, bh, "I'll stand", "secondary")
        self.skip = _Pill(self, "skip", bx + bw + bw2 + 2 * gap, by, bw2, bh, "Hold to skip", "secondary")
        self.foot_id = c.create_text(cx, h - 36 * s, text=FOOT, fill=TEXT_FAINT, font=font(c, "regular", 13 * s))
        self._foot = FOOT

        if left > 0:
            c.tag_bind("snooze", "<ButtonRelease-1>", lambda e: ov.snooze())
        c.tag_bind("stand", "<ButtonRelease-1>", lambda e: ov.stand())
        c.tag_bind("skip", "<ButtonPress-1>", lambda e: ov.hold_start(self))
        c.bind("<ButtonRelease-1>", lambda e: ov.hold_end(), add="+")
        top.bind("<KeyPress-Escape>", lambda e: ov.tk_esc(True))
        top.bind("<KeyRelease-Escape>", lambda e: ov.tk_esc(False))
        self.hwnd = 0

    # ---- updates ----
    def update_ring(self, frac: float) -> None:
        if self._last_frac is not None and abs(frac - self._last_frac) < 1 / 900 and frac > 0:
            return
        self._last_frac = frac
        self.ph_ring = ImageTk.PhotoImage(ring(self.ring_patch, frac, self.ring_w))
        self.c.itemconfigure(self.ring_id, image=self.ph_ring)

    def set_count(self, text: str) -> None:
        if text != self._count_text:
            self._count_text = text
            self.c.itemconfigure(self.count_id, text=text)

    def set_foot(self, text: str) -> None:
        if text != self._foot:
            self._foot = text
            self.c.itemconfigure(self.foot_id, text=text)

    def show(self) -> None:
        self.top.deiconify()

    def after_show(self) -> None:
        self.hwnd = winapi.hwnd_of(self.top)


class BreakOverlay:
    """Shows the break on every monitor and calls on_done(result) exactly once.

    result: completed | skipped | snoozed | standing | escaped | timeout | interrupted | error
    """

    def __init__(self, root: tk.Misc, *, break_s: float, prompt: str, snoozes_left: int, snooze_s: float,
                 next_work_s: float, on_done: Callable[[str], None], on_chime: Callable[[], None],
                 call_check: Optional[Callable[[], Optional[str]]] = None):
        self.root = root
        self.break_s = max(1.0, float(break_s))
        self.snoozes_left = snoozes_left
        self.snooze_s = snooze_s
        self.next_work_s = next_work_s
        self.on_done = on_done
        self.on_chime = on_chime
        self.call_check = call_check
        self.views: List[_View] = []
        self.jobs: list = []
        self.closing = False
        self.completing = False
        self.hold_view: Optional[_View] = None
        self.hold_since = 0.0
        self._tk_esc = False
        self.esc = TapCounter(down=winapi.key_down(winapi.VK_ESCAPE))
        self._esc_job = None
        self._n = 0

        title, detail = split_prompt(prompt)
        t_build = time.monotonic()
        try:
            shot = grab_screenshot()
            vx, vy = winapi.virtual_origin()
            for m in winapi.monitors():
                patch = None
                if shot is not None:
                    box = (m.left - vx, m.top - vy, m.left - vx + m.width, m.top - vy + m.height)
                    patch = shot.crop(box)
                self.views.append(_View(self, m, patch, title, detail))
            for v in self.views:
                v.show()
            root.update_idletasks()
            for v in self.views:
                v.after_show()
            main = self.views[0]
            main.top.focus_force()
            main.c.focus_set()
            winapi.force_foreground(main.hwnd)
        except Exception:
            self.destroy_now()
            raise
        log.info("break screen up on %d monitor(s) in %.2f s: %r", len(self.views),
                 time.monotonic() - t_build, title)
        self.t0 = time.monotonic()
        self._fade(0.0, 1.0)
        self._after(100, self._tick)
        self._after(1500, self._guard)
        self._poll_esc()
        self._after(int((self.break_s + 60) * 1000), lambda: self._failsafe("timeout"))

    # ---------------------------------------------------------------- plumbing
    def _after(self, ms: int, fn) -> None:
        def run():
            if self.closing:
                return
            try:
                fn()
            except Exception:
                log.exception("break screen error; closing it")
                self.finish("error", fade=False)
        self.jobs.append(self.root.after(ms, run))

    def _fade(self, a: float, b: float, then=None, steps: int = 10) -> None:
        def step(i):
            try:
                alpha = a + (b - a) * i / steps
                for v in self.views:
                    v.top.attributes("-alpha", alpha)
            except Exception:
                log.debug("fade step failed", exc_info=True)
                i = steps
            if i < steps:
                self.root.after(FADE_MS // steps, step, i + 1)
            elif then:
                then()
        step(0)

    def _failsafe(self, why: str) -> None:
        log.warning("break screen auto-dismissed (%s)", why)
        self.finish(why, fade=False)

    # --------------------------------------------------------------- the loop
    def _tick(self) -> None:
        now = time.monotonic()
        remaining = self.break_s - (now - self.t0)

        if self.hold_view is not None:
            p = (now - self.hold_since) / SKIP_HOLD_S
            if p >= 1.0:
                self.finish("skipped")
                return
            self.hold_view.skip.progress(p)

        if not self.completing:
            if remaining <= 0:
                self._complete()
            else:
                text = fmt_clock(remaining)
                self._n += 1
                for v in self.views:
                    v.set_count(text)
                    if self._n % 3 == 0:
                        v.update_ring(remaining / self.break_s)
        self._after(100, self._tick)

    def _guard(self) -> None:
        """Stay on top and keep focus; step aside if a call starts."""
        for v in self.views:
            v.top.attributes("-topmost", True)
        if self.hold_view is None and winapi.IS_WINDOWS and self.views:
            ours = {v.hwnd for v in self.views}
            if winapi.foreground_hwnd() not in ours:
                winapi.force_foreground(self.views[0].hwnd)
        if self.call_check is not None and not self.completing:
            reason = self.call_check()
            if reason:
                log.info("call detected during break (%s): stepping aside", reason)
                self.finish("interrupted", fade=False)
                return
        self._after(1500, self._guard)

    def _complete(self) -> None:
        self.completing = True
        log.info("break completed")
        try:
            self.on_chime()
        except Exception:
            log.exception("chime failed")
        for v in self.views:
            v.update_ring(0.0)
            v.set_count("0:00")
            v.c.itemconfigure(v.title_id, text="Nice work")
            v.c.itemconfigure(v.detail_id, text=f"Next break in {fmt_short(self.next_work_s)}")
            v.c.itemconfigure("snooze", state="hidden")
            v.c.itemconfigure("stand", state="hidden")
            v.c.itemconfigure("skip", state="hidden")
        self._after(1600, lambda: self.finish("completed"))

    # ------------------------------------------------------------ user input
    def tk_esc(self, down: bool) -> None:
        """Key events from our own window: they catch presses too short for the polling."""
        self._tk_esc = down
        self._feed_esc(down)

    def _poll_esc(self) -> None:
        if self.closing:
            return
        try:
            down = winapi.key_down(winapi.VK_ESCAPE)
            if winapi.IS_WINDOWS and not down:
                self._tk_esc = False  # its release may have gone to another window
            self._feed_esc(down or self._tk_esc)
        except Exception:
            log.exception("Esc check failed")
        if not self.closing:
            self._esc_job = self.root.after(ESC_POLL_MS, self._poll_esc)

    def _feed_esc(self, down: bool) -> None:
        if self.closing:
            return
        if self.esc.feed(down, time.monotonic()):
            log.info("closed with Esc")
            self.finish("escaped", fade=False)
            return
        left = self.esc.taps - self.esc.count
        text = FOOT if not self.esc.count else f"Press Esc {left} more time{'s' if left > 1 else ''} to close"
        for v in self.views:
            v.set_foot(text)

    def hold_start(self, view: _View) -> None:
        if self.completing or self.closing:
            return
        self.hold_view, self.hold_since = view, time.monotonic()
        view.skip.label("Keep holding…")

    def hold_end(self) -> None:
        if self.hold_view is not None and not self.closing:
            self.hold_view.skip.reset("Hold to skip")
            self.hold_view = None

    def snooze(self) -> None:
        if self.snoozes_left > 0 and not self.completing:
            self.finish("snoozed")

    def stand(self) -> None:
        """Carry on working, standing (standing mode)."""
        if not self.completing:
            self.finish("standing")

    # ---------------------------------------------------------------- closing
    def finish(self, result: str, fade: bool = True) -> None:
        if self.closing:
            return
        self.closing = True
        for j in self.jobs:
            try:
                self.root.after_cancel(j)
            except Exception:
                pass
        self.jobs.clear()
        if self._esc_job is not None:
            self.root.after_cancel(self._esc_job)
        log.info("break screen closing: %s", result)

        def teardown():
            self.destroy_now()
            try:
                self.on_done(result)
            except Exception:
                log.exception("on_done handler failed")
        if fade:
            self._fade(1.0, 0.0, then=teardown, steps=8)
        else:
            teardown()

    def destroy_now(self) -> None:
        self.closing = True
        for v in self.views:
            try:
                v.top.destroy()
            except Exception:
                pass
        self.views = []
