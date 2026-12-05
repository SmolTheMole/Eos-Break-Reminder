"""System-tray icon and menu (pystray, running in its own thread).

Menu clicks never touch Tk directly: they post a callable to the app's queue,
which the Tk thread drains every 100 ms.
"""
from __future__ import annotations

import logging
import threading

from PIL import Image, ImageDraw

log = logging.getLogger(__name__)

def make_icon(state: str = "normal") -> Image.Image:
    """Dark rounded tile with the standing figure: orange normally, grey when paused,
    and an orange tile with a dark figure when a break is overdue."""
    from .ui_common import accent
    S = 256
    acc = accent() + (255,)
    tile, fig = (38, 38, 36, 255), acc
    if state == "paused":
        fig = (150, 148, 140, 255)
    elif state == "deferred":
        tile, fig = acc, (36, 23, 10, 255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, S - 8, S - 8], radius=60, fill=tile)
    cx = S // 2
    d.ellipse([cx - 24, 34, cx + 24, 82], fill=fig)                                          # head
    d.line([(cx, 98), (cx, 166)], fill=fig, width=28)                                       # torso
    d.line([(cx - 44, 142), (cx, 106), (cx + 44, 142)], fill=fig, width=22, joint="curve")  # arms
    d.line([(cx - 34, 220), (cx, 160), (cx + 34, 220)], fill=fig, width=24, joint="curve")  # legs
    for x, y, r in ((cx - 44, 142, 11), (cx + 44, 142, 11), (cx - 34, 220, 12), (cx + 34, 220, 12)):
        d.ellipse([x - r, y - r, x + r, y + r], fill=fig)
    return img.resize((64, 64), Image.LANCZOS)


class Tray:
    def __init__(self, app):
        import pystray
        from pystray import Menu, MenuItem as Item

        self.app = app
        self._state = "normal"
        post = app.post

        def text(fn):
            return lambda item: fn()

        menu = Menu(
            Item(text(app.status_line), None, enabled=False),
            Item(text(lambda: app.summary_lines()[0]), None, enabled=False),
            Item(text(lambda: app.summary_lines()[1]), None, enabled=False),
            Menu.SEPARATOR,
            Item("Break now", lambda: post(app.break_now)),
            Item("Pause", Menu(
                Item("30 minutes", lambda: post(app.pause_for, 30)),
                Item("1 hour", lambda: post(app.pause_for, 60)),
                Item("Until tomorrow", lambda: post(app.pause_until_tomorrow)),
            ), visible=lambda item: not app.is_paused()),
            Item("Resume", lambda: post(app.resume), visible=lambda item: app.is_paused()),
            Item("Gaming mode", Menu(
                Item("Soft nudge", lambda: post(app.set_game_mode, "soft"),
                     checked=lambda item: app.cfg.game_mode == "soft", radio=True),
                Item("Off (silent while gaming)", lambda: post(app.set_game_mode, "off"),
                     checked=lambda item: app.cfg.game_mode == "off", radio=True),
            )),
            Menu.SEPARATOR,
            Item("Settings…", lambda: post(app.open_settings), default=True),
            Item("Open data folder", lambda: post(app.open_data_folder)),
            Menu.SEPARATOR,
            Item("Quit Eos", lambda: post(app.quit)),
        )
        self.icon = pystray.Icon("Eos", make_icon("normal"), "Eos", menu)
        self._thread = threading.Thread(target=self._run, name="tray", daemon=True)

    def _run(self) -> None:
        try:
            self.icon.run()
        except Exception:
            log.exception("tray icon crashed")

    def start(self) -> None:
        self._thread.start()

    def refresh(self) -> None:
        """Update tooltip, icon colour and menu texts (call from the Tk thread)."""
        try:
            state = self.app.icon_state()
            if state != self._state:
                self._state = state
                self.icon.icon = make_icon(state)
            self.icon.title = ("Eos - " + self.app.status_line())[:120]
            self.icon.update_menu()
        except Exception:
            log.debug("tray refresh failed", exc_info=True)

    def stop(self) -> None:
        try:
            self.icon.stop()
        except Exception:
            log.debug("tray stop failed", exc_info=True)
