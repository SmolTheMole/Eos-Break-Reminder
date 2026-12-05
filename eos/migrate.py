"""One-time move from the app's old name (Upright) to Eos.

Copies settings, stats and custom sounds from %APPDATA%\\Upright into %APPDATA%\\Eos (only if Eos has no
settings yet) and removes the old start-with-Windows entry so two copies never launch at sign-in.
The old folder is left alone; delete it whenever you like.
"""
from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

log = logging.getLogger(__name__)

OLD_NAME = "Upright"
COPY_FILES = ("settings.json", "state.json", "breaks.csv")


def migrate_data(new_root: Path, old_root: Path | None = None) -> bool:
    """Copy data from the old folder. Returns True if anything was copied."""
    if old_root is None:
        base = os.environ.get("APPDATA") or str(Path.home() / ".config")
        old_root = Path(base) / OLD_NAME
    if not old_root.is_dir() or (new_root / "settings.json").exists():
        return False
    if not (old_root / "settings.json").exists():
        return False
    copied = []
    try:
        for name in COPY_FILES:
            src = old_root / name
            if src.is_file():
                shutil.copy2(src, new_root / name)
                copied.append(name)
        old_sounds = old_root / "sounds"
        if old_sounds.is_dir():
            for f in old_sounds.iterdir():
                if f.is_file():
                    shutil.copy2(f, new_root / "sounds" / f.name)
                    copied.append("sounds/" + f.name)
    except OSError:
        log.exception("migration from %s failed part-way", old_root)
    if copied:
        log.info("migrated from the old %s folder: %s", OLD_NAME, ", ".join(copied))
    return bool(copied)


def remove_old_autostart() -> bool:
    """Delete the old 'Upright' Run-key value (Windows only). The new entry is written by autostart.sync()."""
    try:
        import winreg
    except ImportError:
        return False
    from .autostart import RUN_KEY
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, OLD_NAME)
        log.info("removed the old '%s' start-with-Windows entry", OLD_NAME)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        log.exception("could not remove the old start-with-Windows entry")
        return False
