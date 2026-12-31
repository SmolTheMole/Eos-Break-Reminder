"""Last line of defence, in its own thread.

If the Tk thread hangs, nothing on screen can be trusted (a frozen break screen
would trap you, and frozen timers would stop reminding you). The watchdog then
starts a fresh copy of Eos and hard-exits this one; Windows removes every
window of a dead process immediately.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from typing import List, Optional

from . import winapi

log = logging.getLogger(__name__)

HANG_S = 45          # UI thread silent this long = hung
ESC_KILL_S = 6       # Esc held this long while a break screen is up...
ESC_SILENT_S = 4     # ...and the UI thread, which reports every second, has gone quiet: it's frozen


class Watchdog(threading.Thread):
    def __init__(self, relaunch_cmd: Optional[List[str]]):
        super().__init__(name="watchdog", daemon=True)
        self.relaunch_cmd = relaunch_cmd
        self.heartbeat = time.time()
        self.overlay_deadline: Optional[float] = None
        self._esc_since: Optional[float] = None

    def beat(self, now: float) -> None:
        self.heartbeat = now

    def overlay_open(self, deadline: float) -> None:
        self.overlay_deadline = deadline

    def overlay_closed(self) -> None:
        self.overlay_deadline = None

    def run(self) -> None:
        last = time.time()
        while True:
            time.sleep(0.5)
            now = time.time()
            if now - last > 5:            # we were asleep (PC suspended): give the UI time to catch up
                self.heartbeat = now
                if self.overlay_deadline:
                    self.overlay_deadline = max(self.overlay_deadline, now + 20)
            last = now
            try:
                self._check(now)
            except Exception:
                log.exception("watchdog check failed")

    def _check(self, now: float) -> None:
        dl = self.overlay_deadline
        if dl is not None:
            if now > dl:
                self._die("break screen still open past its deadline")
            if winapi.key_down(winapi.VK_ESCAPE):
                self._esc_since = self._esc_since or now
                if now - self._esc_since > ESC_KILL_S and now - self.heartbeat > ESC_SILENT_S:
                    self._die("Esc held but the break screen did not close")
            else:
                self._esc_since = None
        if now - self.heartbeat > HANG_S:
            self._die(f"UI thread unresponsive for {now - self.heartbeat:.0f} s")

    def _die(self, why: str) -> None:
        log.critical("WATCHDOG: %s. Restarting Eos.", why)
        if self.relaunch_cmd:
            try:
                flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0  # DETACHED | NEW_GROUP
                subprocess.Popen(self.relaunch_cmd, creationflags=flags, close_fds=True)
            except Exception:
                log.exception("relaunch failed")
        for h in logging.getLogger().handlers:
            try:
                h.flush()
            except Exception:
                pass
        os._exit(3)
