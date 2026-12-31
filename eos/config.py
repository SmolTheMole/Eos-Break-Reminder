"""Settings: defaults, validation and JSON load/save in %APPDATA%\\Eos.

Every value is validated on load, so a hand-edited or half-broken settings.json
never crashes the app: bad values fall back to the default and are logged.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import APP_NAME, hotkey

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- paths
@dataclass
class Paths:
    root: Path

    @classmethod
    def create(cls, test: bool = False) -> "Paths":
        base = os.environ.get("APPDATA") or str(Path.home() / ".config")
        root = Path(base) / APP_NAME
        if test:
            root = root / "test"  # test mode gets its own settings/log/CSV
        root.mkdir(parents=True, exist_ok=True)
        (root / "sounds").mkdir(exist_ok=True)
        return cls(root)

    @property
    def settings(self) -> Path: return self.root / "settings.json"
    @property
    def state(self) -> Path: return self.root / "state.json"
    @property
    def log(self) -> Path: return self.root / "eos.log"
    @property
    def csv(self) -> Path: return self.root / "breaks.csv"
    @property
    def sounds(self) -> Path: return self.root / "sounds"


# ------------------------------------------------------------------------ settings
DEFAULT_PROMPTS = [
    "Stand up and walk | A slow lap around the room is perfect",
    "Lie down with knees bent | Let your lower back settle",
    "Walk around, don't just stand | Keep moving until the timer ends",
    "Refill your water | Walk to the kitchen and back",
    "Look out of a window | Stand, breathe, rest your eyes on something far away",
]

DEFAULT_GAMES = [
    # Full-screen games are detected automatically; list windowed games here.
    "GTA5.exe", "eldenring.exe", "cs2.exe", "VALORANT-Win64-Shipping.exe",
    "r5apex.exe", "FortniteClient-Win64-Shipping.exe", "RocketLeague.exe",
]

DEFAULT_CALL_TITLES = [
    # Case-insensitive substrings of any visible window title.
    "Zoom Meeting", "Zoom Webinar", "Meet - ", "Meet – ",
    "is sharing your screen", "is sharing a window",
]

DEFAULT_CALL_PROCESSES = [
    "CptHost.exe",  # Zoom's screen-sharing helper, only runs while sharing
]


@dataclass
class Config:
    # timer
    work_minutes: float = 35.0
    break_seconds: int = 90
    snooze_minutes: float = 5.0
    max_snoozes: int = 2
    idle_threshold_minutes: float = 3.0
    # alerts
    warning_enabled: bool = True
    warning_seconds: int = 30
    warning_style: str = "cursor"     # "cursor" = countdown next to the pointer, "toast" = corner toast
    chime_enabled: bool = True
    chime_volume: int = 60
    soft_nudge_seconds: int = 20
    nudge_repeat_minutes: float = 10.0
    # cursor nudges
    sit_nudge_enabled: bool = True
    sit_nudge_minutes: float = 20.0
    sit_nudge_repeat_minutes: float = 10.0
    shake_sensitivity: str = "normal"  # gentle | normal | firm
    # posture reminder (the rising arrow)
    posture_enabled: bool = True
    posture_minutes: float = 15.0
    # standing mode (tray or hotkey)
    stand_minutes: float = 45.0       # ends itself after this long, so it can't be forgotten
    stand_hotkey: str = "Ctrl+Alt+S"  # empty = no hotkey
    # break screen
    prompts: list = field(default_factory=lambda: list(DEFAULT_PROMPTS))
    # games and calls
    game_mode: str = "soft"          # "soft" = corner nudge, "off" = silent while gaming
    fullscreen_is_game: bool = True
    game_processes: list = field(default_factory=lambda: list(DEFAULT_GAMES))
    ask_new_apps: bool = True        # ask once whether an app Eos hasn't seen is a game
    call_mode: str = "soft"          # "soft" = corner nudge, "pause" = silent during calls
    detect_mic_camera: bool = True
    call_window_titles: list = field(default_factory=lambda: list(DEFAULT_CALL_TITLES))
    call_processes: list = field(default_factory=lambda: list(DEFAULT_CALL_PROCESSES))
    ignore_processes: list = field(default_factory=lambda: ["explorer.exe"])
    # general
    ignore_idle_when_display_required: bool = True
    check_updates: bool = True       # ask GitHub once a day whether there's a newer version
    start_with_windows: bool = False
    csv_logging: bool = False
    debug_logging: bool = False
    # advanced (settings.json only)
    short_away_seconds: int = 60
    return_grace_seconds: int = 120
    away_window_seconds: int = 300
    sit_nudge_seconds: int = 12       # how long a sitting-time nudge stays if not shaken away
    accent_color: str = "#f2b880"

    # ---------------------------------------------------------------- helpers
    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        cfg = cls()
        for f in fields(cls):
            if f.name not in data:
                continue
            default = getattr(cfg, f.name)
            try:
                value = _coerce(data[f.name], default)
            except (TypeError, ValueError):
                log.warning("settings: bad value for %s: %r (using %r)", f.name, data[f.name], default)
                continue
            setattr(cfg, f.name, value)
        cfg._clamp()
        unknown = set(data) - {f.name for f in fields(cls)}
        if unknown:
            log.info("settings: ignoring unknown keys %s", sorted(unknown))
        return cfg

    def _clamp(self) -> None:
        for name, (lo, hi) in BOUNDS.items():
            v = getattr(self, name)
            nv = min(max(v, lo), hi)
            if nv != v:
                log.warning("settings: %s=%r out of range, clamped to %r", name, v, nv)
                setattr(self, name, type(v)(nv))
        for name, choices in CHOICES.items():
            if getattr(self, name) not in choices:
                log.warning("settings: %s=%r invalid, using %r", name, getattr(self, name), choices[0])
                setattr(self, name, choices[0])
        try:
            self.stand_hotkey = hotkey.normalise(self.stand_hotkey)
        except ValueError as exc:
            log.warning("settings: stand_hotkey %r %s; using %r", self.stand_hotkey, exc, Config.stand_hotkey)
            self.stand_hotkey = Config.stand_hotkey
        if not self.prompts:
            self.prompts = list(DEFAULT_PROMPTS)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def load(cls, path: Path, test: bool = False) -> "Config":
        if not path.exists():
            cfg = cls.from_dict(TEST_OVERRIDES) if test else cls()
            cfg.save(path)
            log.info("settings: created %s", path)
            return cfg
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("top level is not an object")
        except (OSError, ValueError) as exc:
            backup = path.with_suffix(".broken.json")
            log.error("settings: could not read %s (%s); backed up to %s, using defaults", path, exc, backup)
            try:
                os.replace(path, backup)
            except OSError:
                pass
            cfg = cls.from_dict(TEST_OVERRIDES) if test else cls()
            cfg.save(path)
            return cfg
        if test:  # a test folder from an older version: new settings still get their fast test value
            data = {**TEST_OVERRIDES, **data}
        return cls.from_dict(data)

    def save(self, path: Path) -> None:
        _atomic_write_json(path, self.to_dict())


BOUNDS = {
    "work_minutes": (1, 240),
    "break_seconds": (5, 1800),
    "snooze_minutes": (0.5, 60),
    "max_snoozes": (0, 10),
    "idle_threshold_minutes": (0.5, 60),
    "warning_seconds": (5, 300),
    "chime_volume": (0, 100),
    "soft_nudge_seconds": (5, 120),
    "nudge_repeat_minutes": (1, 120),
    "short_away_seconds": (10, 600),
    "return_grace_seconds": (0, 1800),
    "away_window_seconds": (0, 3600),
    "sit_nudge_minutes": (0.25, 180),
    "sit_nudge_repeat_minutes": (0.5, 120),
    "sit_nudge_seconds": (3, 120),
    "posture_minutes": (0.25, 180),
    "stand_minutes": (1, 240),
}
CHOICES = {
    "game_mode": ("soft", "off"),
    "call_mode": ("soft", "pause"),
    "warning_style": ("cursor", "toast"),
    "shake_sensitivity": ("normal", "gentle", "firm"),
}

# --test: fast cycle so everything can be checked in a couple of minutes.
TEST_OVERRIDES = {
    "work_minutes": 1.0,
    "break_seconds": 10,
    "warning_seconds": 10,
    "snooze_minutes": 1.0,
    "idle_threshold_minutes": 1.0,
    "nudge_repeat_minutes": 1.0,
    "soft_nudge_seconds": 10,
    "short_away_seconds": 15,
    "return_grace_seconds": 20,
    "away_window_seconds": 30,
    "sit_nudge_minutes": 0.25,
    "sit_nudge_repeat_minutes": 0.5,
    "posture_minutes": 0.4,
    "stand_minutes": 2.0,
}


def _coerce(value, default):
    if isinstance(default, bool):
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if isinstance(default, int):
        return int(round(float(value)))
    if isinstance(default, float):
        return float(value)
    if isinstance(default, str):
        return str(value)
    if isinstance(default, list):
        if isinstance(value, str):
            value = value.splitlines()
        if not isinstance(value, (list, tuple)):
            raise TypeError("expected a list")
        return [str(v).strip() for v in value if str(v).strip()]
    return value


def _atomic_write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


# --------------------------------------------------------------- small state file
def load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path: Path, state: dict) -> None:
    try:
        _atomic_write_json(path, state)
    except OSError:
        log.exception("could not save state")
