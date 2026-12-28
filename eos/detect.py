"""Works out whether you're gaming, in a call, or just working.

Calls are checked first (a break screen over a meeting is the worst outcome):
  1. microphone or camera currently in use (Windows privacy tracking; covers
     Teams, Zoom, Meet in any browser, Discord voice)
  2. a visible window whose title contains one of your call patterns
  3. a running process from your call-process list
Games:
  4. the foreground app is in your game list
  5. the foreground window is full screen / borderless full screen
  6. Windows reports Direct3D exclusive full screen
"""
from __future__ import annotations

import logging
import os
import time
from typing import Set

from . import winapi
from .core import Context

log = logging.getLogger(__name__)

try:
    import psutil
except ImportError:  # optional: only needed for the call-process list
    psutil = None


def _norm(names) -> Set[str]:
    return {n.strip().lower() for n in names if n and n.strip()}


class Detector:
    def __init__(self, cfg):
        self.own_pid = os.getpid()
        self._procs = (0.0, set())
        self._last = ""
        self.update(cfg)

    def update(self, cfg) -> None:
        self.cfg = cfg
        self.games = _norm(cfg.game_processes)
        self.call_procs = _norm(cfg.call_processes)
        self.ignore = _norm(cfg.ignore_processes)
        self.call_titles = [t.lower() for t in cfg.call_window_titles if t.strip()]

    def _ignored(self, app: str) -> bool:
        a = app.lower()
        return a in self.ignore or a.rsplit(".", 1)[0] in {i.rsplit(".", 1)[0] for i in self.ignore}

    def _running(self) -> Set[str]:
        stamp, names = self._procs
        if time.monotonic() - stamp < 5:
            return names
        names = set()
        if psutil is not None:
            for p in psutil.process_iter(["name"]):
                n = p.info.get("name")
                if n:
                    names.add(n.lower())
        self._procs = (time.monotonic(), names)
        return names

    def detect(self, during_break: bool = False) -> Context:
        d: dict = {}
        try:
            ctx = self._detect(d, during_break)
        except Exception:
            log.exception("detection failed; assuming normal use")
            ctx = Context("normal", "", details=d)
        text = ctx.describe()
        if text != self._last:
            log.info("context: %s", text)
            self._last = text
        return ctx

    def _detect(self, d: dict, during_break: bool) -> Context:
        cfg = self.cfg
        fg = winapi.foreground_info()
        quns = winapi.notification_state()
        disp = winapi.display_required()
        d.update(quns=quns, display_required=disp,
                 fg_process=fg.process if fg else "", fg_path=fg.path if fg else "", fg_title=(fg.title[:60] if fg else ""),
                 fg_fullscreen=bool(fg and fg.fullscreen), fg_own=bool(fg and fg.pid == self.own_pid))

        # ---- calls ----
        call = ""
        if cfg.detect_mic_camera:
            users = [(a, dev) for a, dev in winapi.mic_camera_users() if not self._ignored(a)]
            d["mic_cam"] = ", ".join(f"{a} ({dev})" for a, dev in users)
            if users:
                call = f"{users[0][1]} in use by {users[0][0]}"
        if not call and self.call_titles:
            for title in winapi.visible_window_titles():
                low = title.lower()
                if any(p in low for p in self.call_titles):
                    call = f"window “{title[:50]}”"
                    break
        if not call and self.call_procs:
            hit = self.call_procs & self._running()
            if hit:
                call = f"process {sorted(hit)[0]}"
        if call:
            return Context("call", call, False, disp, d)
        if during_break:
            return Context("normal", "", False, disp, d)

        # ---- games ----
        game = ""
        exclusive = quns == 3
        if fg and fg.pid != self.own_pid and not self._ignored(fg.process):
            p = fg.process.lower()
            if p in self.games:
                game = f"game {fg.process}"
            elif cfg.fullscreen_is_game and (fg.fullscreen or exclusive):
                game = f"full screen {fg.process or fg.cls}"
        elif exclusive and cfg.fullscreen_is_game:
            game = "exclusive full-screen app"
        if game:
            return Context("game", game, exclusive, disp, d)
        return Context("normal", "", False, disp, d)
