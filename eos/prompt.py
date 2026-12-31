"""Small question cards with two real buttons ("Is it a game?", "Eos 1.4 is available").

Unlike the nudges it can be clicked, so it's an ordinary Tk window, marked so
that Windows never gives it the keyboard: your typing and your game keep the
focus. It sits near the top right, clear of window buttons and of the bottom
corner, where many games have their map. It goes away by itself.
"""
from __future__ import annotations

import logging
import tkinter as tk
from typing import Callable, Optional

from PIL import ImageTk

from . import winapi
from .nudges import pointer
from .ui_common import GREY as G
from .ui_common import ON_ACCENT, TEXT, TEXT_DIM, accent_hex, font, mix, rounded_layer

log = logging.getLogger(__name__)
BG, EDGE = "#1b2027", "#2d353f"


class QuestionCard:
    """on_answer gets True (first button), False (second) or None (no answer), exactly once."""

    def __init__(self, root: tk.Misc, title: str, body: str, yes: str, no: str,
                 on_answer: Callable[[Optional[bool]], None], seconds: float = 20):
        self.root, self.on_answer = root, on_answer
        self.closed = False
        self._photos: list = []
        mon = winapi.monitor_at(*pointer(root))
        s = self.s = mon.scale
        w, pad = int(372 * s), int(18 * s)
        before = winapi.foreground_hwnd()

        t = self.top = tk.Toplevel(root)
        t.withdraw()
        t.overrideredirect(True)
        t.configure(bg=BG)
        t.attributes("-topmost", True)
        t.attributes("-alpha", 0.0)
        c = self.c = tk.Canvas(t, width=w, height=10, bg=BG, highlightthickness=0, bd=0)
        c.pack()
        y = pad
        for text, kind, px, color, gap in (
                (title, "semibold", 15, TEXT, 5),
                (body, "regular", 13, TEXT_DIM, 14)):
            i = c.create_text(pad, y, text=text, anchor="nw", fill=color, width=w - 2 * pad, font=font(c, kind, px * s))
            y = c.bbox(i)[3] + int(gap * s)
        bh, bw, gap = int(36 * s), int(126 * s), int(10 * s)
        self._button("yes", pad, y, bw, bh, yes, accent_hex(), ON_ACCENT, True)
        self._button("no", pad + bw + gap, y, bw, bh, no, G["control"], TEXT, False)
        h = y + bh + pad
        c.configure(height=h)
        c.create_rectangle(0, 0, w - 1, h - 1, outline=EDGE)

        x = mon.work_left + mon.work_width - w - int(20 * s)
        t.geometry(f"{w}x{h}+{x}+{mon.work_top + int(72 * s)}")
        t.deiconify()
        t.update_idletasks()
        hwnd = winapi.hwnd_of(t)
        winapi.make_no_activate(hwnd)
        winapi.round_corners(hwnd)
        t.attributes("-alpha", 1.0)
        if hwnd and before and winapi.foreground_hwnd() == hwnd:
            log.warning("the question card took the focus; giving it back")
            winapi.force_foreground(before)
        self._job = root.after(int(seconds * 1000), self._answer, None)
        log.info("question card: %s", title)

    def _button(self, tag, x, y, w, h, label, fill, text_color, answer) -> None:
        def pill(color):
            rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
            ph = ImageTk.PhotoImage(rounded_layer((w, h), h / 2, rgb + (255,)))
            self._photos.append(ph)
            return ph
        c, normal, hover = self.c, pill(fill), pill(mix(fill, "#ffffff", 0.12))
        img = c.create_image(x, y, image=normal, anchor="nw", tags=(tag,))
        c.create_text(x + w / 2, y + h / 2, text=label, fill=text_color, tags=(tag,), font=font(c, "medium", 13 * self.s))

        def over(on):
            c.itemconfigure(img, image=hover if on else normal)
            c.configure(cursor="hand2" if on else "")
        c.tag_bind(tag, "<Enter>", lambda e: over(True))
        c.tag_bind(tag, "<Leave>", lambda e: over(False))
        c.tag_bind(tag, "<ButtonRelease-1>", lambda e: self._answer(answer))

    def close(self) -> None:
        """Something more important needs the screen: counts as no answer."""
        self._answer(None)

    def _answer(self, answer: Optional[bool]) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.root.after_cancel(self._job)
            self.top.destroy()
        except Exception:
            log.debug("closing the question card failed", exc_info=True)
        try:
            self.on_answer(answer)
        except Exception:
            log.exception("question card handler failed")


def ask_is_game(root: tk.Misc, exe: str, on_answer: Callable[[Optional[bool]], None]) -> QuestionCard:
    name = exe[:-4] if exe.lower().endswith(".exe") else exe
    name = name if len(name) <= 30 else name[:29] + "…"
    return QuestionCard(root, f"New app: {name}",
                        "Is it a game? Games get a small corner nudge instead of the full break screen.",
                        "It's a game", "Not a game", on_answer)


def ask_update(root: tk.Misc, version: str, on_answer: Callable[[Optional[bool]], None]) -> QuestionCard:
    return QuestionCard(root, f"Eos {version} is available",
                        "It installs by itself and Eos restarts. Your settings are kept.",
                        "Update", "Later", on_answer, seconds=30)
