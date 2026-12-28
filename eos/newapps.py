"""Notices apps Eos hasn't seen before, so it can ask "is this a game?" once.

AppWatch is plain logic (unit-tested); prompt.py draws the question and app.py
connects the two. Answers are kept in state.json: "game" adds the .exe to the
game list in the settings, "not a game" is remembered so it's never asked again.
"""
from __future__ import annotations

import os
from typing import Dict, Iterable, Optional, Set

SETTLE_S = 8        # in front this long before asking, so splash screens and quick looks don't count
GAP_S = 60          # never two questions in quick succession
MAX_IGNORED = 3     # asked this often without an answer: take it as "not a game"

# Common apps nobody needs to be asked about. Lower case, without .exe.
KNOWN = set("""
chrome msedge firefox brave opera vivaldi arc zen librewolf iexplore
winword excel powerpnt outlook olk onenote msaccess visio soffice libreoffice acrobat acrord32 foxitpdfreader sumatrapdf
ms-teams teams slack discord zoom webex skype whatsapp whatsapp.root telegram signal thunderbird
code cursor devenv idea64 pycharm64 webstorm64 clion64 rider64 studio64 sublime_text notepad++ windowsterminal wt
python pythonw py pyw claude chatgpt notion obsidian spotify applemusic itunes vlc mpc-hc64 mpv
photoshop illustrator indesign lightroom figma gimp blender inkscape obs64 photos
7zfm 7zg winrar everything powertoys greenshot sharex onedrive dropbox keepass keepassxc 1password bitwarden
eos applicationframehost
""".split())


def _base(exe: str) -> str:
    low = exe.strip().lower()
    return low[:-4] if low.endswith(".exe") else low


def is_system(path: str, windir: Optional[str] = None) -> bool:
    """Part of Windows itself (Explorer, Notepad, Task Manager...)."""
    root = (windir or os.environ.get("SystemRoot") or r"C:\Windows").rstrip("\\").lower() + "\\"
    return path.lower().startswith(root)


class AppWatch:
    def __init__(self, saved: Optional[dict] = None):
        saved = saved if isinstance(saved, dict) else {}
        no, asked = saved.get("not_games"), saved.get("asked")
        self.not_games: Set[str] = {str(x) for x in no} if isinstance(no, list) else set()
        self.asked: Dict[str, int] = ({str(k): v for k, v in asked.items() if isinstance(v, int)}
                                      if isinstance(asked, dict) else {})
        self._this_run: Set[str] = set()   # one question per app per run
        self._front = ""
        self._since = 0.0
        self._last_ask = float("-inf")

    def to_dict(self) -> dict:
        return {"not_games": sorted(self.not_games), "asked": dict(sorted(self.asked.items()))}

    def feed(self, now: float, exe: str, path: str, skip: Iterable[str], ok: bool) -> bool:
        """Call with the app in front. True: ask about it now.

        skip: apps with a known answer (game list, ignore list). ok: this is a good moment."""
        key = exe.strip().lower()
        if key != self._front:
            self._front, self._since = key, now
        if (not key or not ok or now - self._since < SETTLE_S or now - self._last_ask < GAP_S
                or key in self._this_run or key in self.not_games or _base(key) in KNOWN
                or _base(key) in {_base(s) for s in skip} or is_system(path)):
            return False
        self._last_ask = now
        self._this_run.add(key)
        return True

    def answered(self, exe: str, game: Optional[bool]) -> None:
        """game: True, False, or None when the question was ignored."""
        key = exe.strip().lower()
        if game is None:
            self.asked[key] = self.asked.get(key, 0) + 1
            if self.asked[key] < MAX_IGNORED:
                return
        self.asked.pop(key, None)
        if game:
            self.not_games.discard(key)
        else:
            self.not_games.add(key)

    def forget(self) -> None:
        self.not_games.clear()
        self.asked.clear()
        self._this_run.clear()
        self._last_ask = float("-inf")
