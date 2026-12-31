"""Finds, downloads and starts updates. No Tk here: app.py shows the results.

A check asks GitHub for this project's latest release and compares versions. It
sends nothing about you or your PC. An update is the release's Eos-Setup.exe; it
only runs if its SHA-256 matches the one GitHub lists for it. The setup then
replaces Eos and starts it again (installer/eos.iss).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from . import __version__

log = logging.getLogger(__name__)

REPO = "SmolTheMole/Eos-Break-Reminder"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"   # leaves out drafts and pre-releases
PAGE_URL = f"https://github.com/{REPO}/releases/latest"
FILE_URL = f"https://github.com/{REPO}/releases/download/"
SETUP = "Eos-Setup.exe"
TEMP_PREFIX = "Eos-update-"
MAX_BYTES = 300 * 1024 * 1024
FIRST_CHECK_S = 60          # after starting
CHECK_EVERY_S = 24 * 3600
RETRY_S = 3600              # after a failed check (offline, say)


class UpdateError(Exception):
    """Its text is meant for the person using Eos."""


@dataclass(frozen=True)
class Release:
    version: str            # "1.4"
    url: str
    size: int
    sha256: str


def parse_version(text: str) -> Tuple[int, ...]:
    """'v1.3' -> (1, 3). () if it isn't a version. Trailing zeros don't matter: 1.3 = 1.3.0."""
    m = re.fullmatch(r"v?\.?(\d+(?:\.\d+)*)", str(text).strip().lower())
    parts = [int(p) for p in m.group(1).split(".")] if m else []
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def newer(candidate: str, current: str) -> bool:
    return bool(parse_version(candidate)) and parse_version(candidate) > parse_version(current)


def read_release(data: dict) -> Optional[Release]:
    """The release's setup file, or None if it has none (yet: it's attached a minute after publishing)."""
    tag = str(data.get("tag_name") or "")
    if not parse_version(tag) or data.get("draft") or data.get("prerelease"):
        return None
    for a in data.get("assets") or []:
        digest = str(a.get("digest") or "").lower()
        url = str(a.get("browser_download_url") or "")
        if (a.get("name") == SETUP and a.get("state") == "uploaded" and url.startswith(FILE_URL)
                and re.fullmatch(r"sha256:[0-9a-f]{64}", digest) and 0 < int(a.get("size") or 0) <= MAX_BYTES):
            return Release(tag.lower().lstrip("v."), url, int(a["size"]), digest.split(":")[1])
    return None


def _open(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": "Eos-Break-Reminder",
                                               "Accept": "application/vnd.github+json, application/octet-stream"})
    r = urllib.request.urlopen(req, timeout=timeout)
    if not r.geturl().startswith("https://"):
        r.close()
        raise UpdateError("The download was redirected somewhere unsafe.")
    return r


def latest() -> Optional[Release]:
    with _open(LATEST_URL, 15) as r:
        return read_release(json.loads(r.read(5_000_000)))


def download(rel: Release, folder: Path) -> Path:
    """Saves the setup file, and refuses it unless size and SHA-256 are right."""
    path = folder / SETUP
    sha, got = hashlib.sha256(), 0
    with _open(rel.url, 30) as r, open(path, "wb") as f:
        while chunk := r.read(256 * 1024):
            got += len(chunk)
            if got > rel.size:
                break
            sha.update(chunk)
            f.write(chunk)
    if got != rel.size or sha.hexdigest() != rel.sha256:
        path.unlink(missing_ok=True)
        raise UpdateError("The download was incomplete or damaged.")
    return path


def clean_up() -> None:
    """Removes setup files left behind by earlier updates."""
    for d in Path(tempfile.gettempdir()).glob(TEMP_PREFIX + "*"):
        shutil.rmtree(d, ignore_errors=True)


def setup_command(setup: Path, running: str) -> List[str]:
    return [str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/RELAUNCH={running}"]


def clean_env(env: dict) -> dict:
    """Without PyInstaller's private variables: the new Eos must not think it's a child of this one."""
    out = {k: v for k, v in env.items() if not k.upper().startswith(("_PYI", "_MEI"))}
    out["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return out


def start_setup(setup: Path) -> None:
    """Starts the installer, which waits for this Eos to quit."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)  # PyInstaller's setting would be inherited
    p = subprocess.Popen(setup_command(setup, sys.executable), cwd=str(setup.parent), close_fds=True,
                         env=clean_env(dict(os.environ)))
    try:
        code = p.wait(1.5)
    except subprocess.TimeoutExpired:
        return  # up and running
    raise UpdateError(f"The installer stopped right away (code {code}).")


def can_install() -> bool:
    """Only the ready-made Windows app can replace itself; from source there's git."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


class Updater:
    """Runs the slow parts on a thread; results come back through post(fn, ...) on the Tk thread."""

    def __init__(self, post: Callable, current: str = __version__):
        self.post = post
        self.current = current
        self.available: Optional[Release] = None
        self.busy = False

    def _run(self, work: Callable, done: Callable) -> bool:
        if self.busy:
            return False
        self.busy = True

        def body():
            result, error = None, ""
            try:
                result = work()
            except UpdateError as exc:
                error = str(exc)
            except Exception as exc:
                log.info("update: %s: %s", type(exc).__name__, exc)
                error = "Couldn't reach GitHub." if isinstance(exc, OSError) else "Something went wrong."

            def finish():
                self.busy = False
                done(result, error)
            self.post(finish)
        threading.Thread(target=body, name="update", daemon=True).start()
        return True

    def check(self, done: Callable[[Optional[Release], str], None]) -> bool:
        """done(release or None if up to date, error text)"""
        def finish(rel, error):
            if not error:
                self.available = rel if rel and newer(rel.version, self.current) else None
                log.info("update check: running %s, latest %s", self.current,
                         rel.version if rel else "has no setup file")
            done(self.available, error)
        return self._run(latest, finish)

    def fetch(self, done: Callable[[Optional[Path], str], None]) -> bool:
        """Downloads the available update. done(path to the checked setup file, error text)"""
        rel = self.available
        if rel is None:
            return False
        return self._run(lambda: download(rel, Path(tempfile.mkdtemp(prefix=TEMP_PREFIX))), done)
