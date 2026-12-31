"""Settings window: Frosted layout (sidebar + cards) in Claude-like muted greys.

Save applies everything immediately, no restart.
"""
from __future__ import annotations

import logging
import time
from dataclasses import asdict
from typing import Callable, Dict, List, Optional

import customtkinter as ctk

from . import __version__, hotkey, winapi
from .config import Config
from .ui_common import GREY as G
from .ui_common import ON_ACCENT, accent_hex, apply_window_icon, fmt_clock, mix, tk_family

log = logging.getLogger(__name__)

SECTIONS = [
    ("timer", "Timer", "When breaks happen and how long they wait for you."),
    ("break", "Break screen", "What you see while you're on a break."),
    ("nudges", "Cursor nudges", "Small reminders that float next to your pointer. Shake the mouse to send one away."),
    ("posture", "Posture", "A glowing arrow rises on screen to remind you to sit tall."),
    ("standing", "Standing", "For a standing desk: tell Eos you're up, and it stops counting that as sitting."),
    ("sound", "Sound", "Chimes for the heads-up, nudges and the end of a break."),
    ("games", "Games & calls", "Never cover a game or a meeting: these get a soft corner nudge instead."),
    ("general", "General", "Startup, updates, idle detection and logs."),
]
FOOTER_ACTION = {"nudges": "Try a nudge", "posture": "Play it now", "standing": "Try the nudge"}


def _minutes(v: float) -> str:
    return f"{v:g} min"


def _seconds(v: float) -> str:
    return fmt_clock(v) if v >= 60 else f"{int(v)} s"


class Segmented:
    """Pill segmented control; the selected option is filled with the accent."""

    def __init__(self, parent, options: Dict[str, str], value, fonts):
        self.value = value
        self.frame = ctk.CTkFrame(parent, fg_color=G["control"], corner_radius=12)
        self.buttons = {}
        for key, label in options.items():
            b = ctk.CTkButton(self.frame, text=label, height=32, width=40, corner_radius=9, border_width=0,
                              font=fonts["body13"], command=lambda k=key: self.set(k))
            b.pack(side="left", padx=3, pady=3)
            self.buttons[key] = b
        self.set(value)

    def set(self, key) -> None:
        self.value = key
        for k, b in self.buttons.items():
            on = k == key
            b.configure(fg_color=accent_hex() if on else G["control"],
                        hover_color=accent_hex() if on else G["control_hover"],
                        text_color=ON_ACCENT if on else G["text2"])

    def get(self):
        return self.value


class SettingsWindow:
    def __init__(self, root, app):
        self.app = app
        self.root = root
        self.getters: Dict[str, Callable] = {}
        self.textboxes: Dict[str, ctk.CTkTextbox] = {}
        self.pages: Dict[str, ctk.CTkScrollableFrame] = {}
        self.nav: Dict[str, ctk.CTkButton] = {}
        self.current = ""
        self._jobs: List[str] = []
        cfg: Config = app.cfg
        ctk.set_appearance_mode("dark")
        acc = accent_hex()
        self.nav_sel = mix(G["sidebar"], acc, 0.14)

        fam = {k: tk_family(root, k) for k in ("regular", "medium", "semibold")}
        self.f = {
            "h1": ctk.CTkFont(family=fam["semibold"], size=22),
            "card": ctk.CTkFont(family=fam["semibold"], size=15),
            "eyebrow": ctk.CTkFont(family=fam["semibold"], size=12),
            "body": ctk.CTkFont(family=fam["regular"], size=14),
            "body13": ctk.CTkFont(family=fam["regular"], size=13),
            "value": ctk.CTkFont(family=fam["semibold"], size=14),
            "small": ctk.CTkFont(family=fam["regular"], size=12),
            "nav": ctk.CTkFont(family=fam["regular"], size=14),
            "nav_on": ctk.CTkFont(family=fam["semibold"], size=14),
            "button": ctk.CTkFont(family=fam["medium"], size=14),
        }

        w = self.win = ctk.CTkToplevel(root, fg_color=G["window"])
        w.title("Eos settings" + ("  [TEST MODE]" if app.test_mode else ""))
        apply_window_icon(w, delay_ms=300)
        w.geometry("880x760")
        w.minsize(720, 560)
        w.protocol("WM_DELETE_WINDOW", self.close)

        # ---- footer (packed first so it always stays visible)
        foot = ctk.CTkFrame(w, fg_color=G["window"], corner_radius=0, height=64)
        foot.pack(side="bottom", fill="x")
        ctk.CTkFrame(foot, fg_color=G["line"], height=1, corner_radius=0).pack(side="top", fill="x")
        bar = ctk.CTkFrame(foot, fg_color="transparent")
        bar.pack(fill="x", padx=20, pady=12)
        self.action = ctk.CTkButton(bar, text="Preview break", height=40, corner_radius=20, border_width=1,
                                    border_color="#4a4944", fg_color="transparent", hover_color=G["nav_hover"],
                                    text_color=G["text"], font=self.f["button"], command=self._footer_action)
        self.action.pack(side="left")
        self.status = ctk.CTkLabel(bar, text="", font=self.f["small"], text_color=G["text3"])
        self.status.pack(side="left", padx=14)
        ctk.CTkButton(bar, text="Save", width=96, height=40, corner_radius=20, fg_color=acc,
                      hover_color=mix(acc, "#ffffff", 0.12), text_color=ON_ACCENT, font=self.f["card"],
                      command=self.save).pack(side="right")
        ctk.CTkButton(bar, text="Close", width=84, height=40, corner_radius=20, fg_color=G["control"],
                      hover_color=G["control_hover"], text_color=G["text"], font=self.f["button"],
                      command=self.close).pack(side="right", padx=10)

        # ---- sidebar + content
        body = ctk.CTkFrame(w, fg_color=G["window"], corner_radius=0)
        body.pack(side="top", fill="both", expand=True)
        side = ctk.CTkFrame(body, fg_color=G["sidebar"], corner_radius=0, width=200)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        ctk.CTkFrame(body, fg_color=G["line"], width=1, corner_radius=0).pack(side="left", fill="y")
        ctk.CTkLabel(side, text="Eos", font=self.f["card"], text_color=G["text"], anchor="w").pack(
            fill="x", padx=24, pady=(22, 14))
        for key, label, _ in SECTIONS:
            b = ctk.CTkButton(side, text=label, anchor="w", height=38, corner_radius=10, border_width=0,
                              fg_color="transparent", hover_color=G["nav_hover"], text_color=G["text2"],
                              font=self.f["nav"], command=lambda k=key: self.show(k))
            b.pack(fill="x", padx=12, pady=2)
            self.nav[key] = b
        self.content = ctk.CTkFrame(body, fg_color=G["window"], corner_radius=0)
        self.content.pack(side="left", fill="both", expand=True)

        builders = {"timer": self._timer, "break": self._break, "nudges": self._nudges, "posture": self._posture, "standing": self._standing,
                    "sound": self._sound, "games": self._games, "general": self._general}
        for key, label, sub in SECTIONS:
            page = ctk.CTkScrollableFrame(self.content, fg_color=G["window"], corner_radius=0,
                                          scrollbar_button_color=G["control"],
                                          scrollbar_button_hover_color=G["control_hover"])
            page.grid_columnconfigure(0, weight=1)
            self.pages[key] = page
            self._header(page, key, label, sub)
            builders[key](page, cfg)
        self.show("timer")

        w.after(150, self._raise)
        self._jobs.append(w.after(300, self._refresh))

    # ============================================================ pages
    def _timer(self, p, cfg):
        c = self._card(p, eyebrow="WORK TIMER")
        self._slider(c, "work_minutes", "Break every", 1, 120, 1, _minutes, cfg.work_minutes)
        self._slider(c, "idle_threshold_minutes", "Count as a natural break after idle for", 0.5, 15, 0.5,
                     _minutes, cfg.idle_threshold_minutes,
                     hint="Being away from mouse and keyboard this long resets the timer. "
                          "Locking the PC or sleep counts too.")
        c = self._card(p, eyebrow="SNOOZE")
        self._slider(c, "snooze_minutes", "Snooze length", 1, 30, 1, _minutes, cfg.snooze_minutes)
        self._segmented(c, "max_snoozes", "Snoozes allowed per break", {i: str(i) for i in range(6)},
                        cfg.max_snoozes)

    def _break(self, p, cfg):
        c = self._card(p, eyebrow="BREAK")
        self._slider(c, "break_seconds", "Break length", 10, 600, 5, _seconds, cfg.break_seconds, integer=True)
        c = self._card(p, eyebrow="PROMPTS")
        self._textbox(c, "prompts", cfg.prompts, 200,
                      "One per line, shown in rotation. A smaller second line goes after a |, "
                      "e.g.  Stand up and walk | A slow lap around the room")

    def _nudges(self, p, cfg):
        c = self._card(p, title="Break countdown", subtitle="Counts down before each break so it never catches "
                       "you off guard. Solid orange for the last 5 seconds.", switch=("warning_enabled",
                                                                                       cfg.warning_enabled))
        self._slider(c, "warning_seconds", "Start counting", 5, 120, 5, lambda v: f"{int(v)} s before",
                     cfg.warning_seconds, integer=True)
        self._segmented(c, "warning_style", "Show it", {"cursor": "Next to the cursor", "toast": "Corner toast"},
                        cfg.warning_style)
        c = self._card(p, title="Sitting time", subtitle="Tells you how long it's been since you last stood up "
                       "(or how long you've been standing, in standing mode).",
                       switch=("sit_nudge_enabled", cfg.sit_nudge_enabled))
        self._slider(c, "sit_nudge_minutes", "Show after sitting for", 5, 60, 5, _minutes, cfg.sit_nudge_minutes)
        self._slider(c, "sit_nudge_repeat_minutes", "Then again every", 5, 30, 5, _minutes,
                     cfg.sit_nudge_repeat_minutes)
        c = self._card(p, title="Shake to dismiss")
        self._segmented(c, "shake_sensitivity", "Sensitivity", {"gentle": "Gentle", "normal": "Normal",
                                                                "firm": "Firm"}, cfg.shake_sensitivity,
                        hint="A few quick left-right moves sends a nudge away with a little poof. "
                             "Nudges never appear over games or full-screen apps; those keep the corner nudge.")

    def _posture(self, p, cfg):
        c = self._card(p, title="Posture reminder", subtitle="Plays once, in the middle of the screen you're on. "
                       "It never takes focus or blocks clicks.", switch=("posture_enabled", cfg.posture_enabled))
        self._slider(c, "posture_minutes", "Every", 5, 60, 5, _minutes, cfg.posture_minutes,
                     hint="Skipped while you're gaming, in a call, away, or about to take a break. "
                          "Keeps playing in standing mode.")

    def _standing(self, p, cfg):
        c = self._card(p, eyebrow="STANDING TIME")
        self._slider(c, "stand_minutes", "Nudge me to change position after", 5, 120, 5, _minutes, cfg.stand_minutes,
                     hint="Standing mode then switches itself off and the sitting timer starts, so you can't forget "
                          "it. Stepping away or locking the PC ends it too.")
        c = self._card(p, eyebrow="SWITCH IT ON AND OFF")
        self._entry(c, "stand_hotkey", "Hotkey", cfg.stand_hotkey,
                    hint="Works in any app. For example Ctrl+Alt+S, Ctrl+Shift+F9 or Win+Shift+U; leave it empty for "
                         "none. You can also use the tray menu, or I'll stand on the break screen. If AltGr plus this letter types a "
                         "character on your keyboard, pick another one.")

    def _sound(self, p, cfg):
        c = self._card(p, title="Chimes", subtitle="Heads-up, soft nudges and the end of each break.",
                       switch=("chime_enabled", cfg.chime_enabled))
        self._slider(c, "chime_volume", "Volume", 0, 100, 5, lambda v: f"{int(v)} %", cfg.chime_volume,
                     integer=True)
        self._button(c, "Test chime", self._test_chime)

    def _games(self, p, cfg):
        c = self._card(p, eyebrow="GAMING")
        self._segmented(c, "game_mode", "While gaming", {"soft": "Soft nudge", "off": "Off (silent)"}, cfg.game_mode)
        self._switch_row(c, "fullscreen_is_game", "Treat any full-screen app as a game", cfg.fullscreen_is_game,
                         hint="Also covers full-screen video and slideshows. Normal maximised windows don't count.")
        self._textbox(c, "game_processes", cfg.game_processes, 110,
                      "Game processes, one .exe per line. Only needed for windowed games.")
        self._switch_row(c, "ask_new_apps", "Ask me about apps Eos hasn't seen", cfg.ask_new_apps,
                         hint="One small question per app: is it a game? A yes adds it to the list above. "
                              "Common apps such as browsers and Office are left out.")
        self._button(c, "Ask about all apps again", self._ask_again)
        c = self._card(p, eyebrow="CALLS AND SCREEN SHARING")
        self._segmented(c, "call_mode", "During calls", {"soft": "Soft nudge", "pause": "Pause (silent)"},
                        cfg.call_mode)
        self._switch_row(c, "detect_mic_camera", "A call is when any app uses the microphone or camera",
                         cfg.detect_mic_camera, hint="Catches Teams, Zoom, Meet in a browser and Discord voice.")
        self._textbox(c, "call_window_titles", cfg.call_window_titles, 90,
                      "Window titles that mean a call (case-insensitive, part of the title is enough).")
        self._textbox(c, "call_processes", cfg.call_processes, 60,
                      "Processes that mean a call or screen share whenever they run.")
        c = self._card(p, eyebrow="SOFT NUDGES")
        self._slider(c, "soft_nudge_seconds", "Nudge stays on screen for", 5, 60, 5, _seconds,
                     cfg.soft_nudge_seconds, integer=True)
        self._slider(c, "nudge_repeat_minutes", "Repeat it every", 1, 30, 1, _minutes, cfg.nudge_repeat_minutes,
                     hint="Until you step away. The real break screen follows once the game or call ends.")
        c = self._card(p, eyebrow="EXCEPTIONS")
        self._textbox(c, "ignore_processes", cfg.ignore_processes, 60,
                      "Never treat these as a game or call (e.g. an app that always holds the mic).")
        c = self._card(p, eyebrow="DETECTED RIGHT NOW")
        self.diag = ctk.CTkLabel(c, text="…", justify="left", anchor="w", font=self.f["small"],
                                 text_color=G["text2"], wraplength=540)
        self.diag.pack(fill="x", pady=(0, 2))

    def _general(self, p, cfg):
        c = self._card(p, eyebrow="STARTUP")
        self._switch_row(c, "start_with_windows", "Start Eos when I sign in to Windows", cfg.start_with_windows,
                         hint="Ignored while running in --test mode." if self.app.test_mode else None)
        c = self._card(p, eyebrow="UPDATES")
        self._switch_row(c, "check_updates", "Check for updates once a day", cfg.check_updates,
                         hint=f"You have Eos {__version__}. A check only asks GitHub for the latest version number, "
                              "and nothing installs until you click Update.")
        self._button(c, "Check now", self._check_updates)
        c = self._card(p, eyebrow="IDLE DETECTION")
        self._switch_row(c, "ignore_idle_when_display_required",
                         "Don't count idle time as a break while a video or game keeps the screen awake",
                         cfg.ignore_idle_when_display_required,
                         hint="Watching something without touching the mouse is still sitting.")
        c = self._card(p, eyebrow="LOGGING")
        self._switch_row(c, "csv_logging", "Log every break to breaks.csv", cfg.csv_logging)
        self._switch_row(c, "debug_logging", "Detailed debug log (eos.log)", cfg.debug_logging)
        self._button(c, "Open data folder", self.app.open_data_folder)
        ctk.CTkLabel(c, text=f"Settings file: {self.app.paths.settings}", font=self.f["small"],
                     text_color=G["text3"], wraplength=540, justify="left", anchor="w").pack(fill="x", pady=(10, 0))

    # ========================================================= builders
    def _header(self, page, key, label, sub) -> None:
        row = ctk.CTkFrame(page, fg_color="transparent")
        row.pack(fill="x", padx=28, pady=(26, 10))
        left = ctk.CTkFrame(row, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left, text=label, font=self.f["h1"], text_color=G["text"], anchor="w").pack(fill="x")
        ctk.CTkLabel(left, text=sub, font=self.f["body13"], text_color=G["text3"], anchor="w", justify="left",
                     wraplength=470).pack(fill="x", pady=(4, 0))
        if key == "timer":
            chip = ctk.CTkFrame(row, fg_color=G["control"], corner_radius=15, height=30)
            chip.pack(side="right", anchor="n", pady=(4, 0))
            ctk.CTkLabel(chip, text="●", font=self.f["small"], text_color=accent_hex(), width=10).pack(
                side="left", padx=(12, 6))
            self.chip = ctk.CTkLabel(chip, text="", font=self.f["small"], text_color=G["text2"])
            self.chip.pack(side="left", padx=(0, 14), pady=5)

    def _card(self, page, eyebrow: Optional[str] = None, title: Optional[str] = None,
              subtitle: Optional[str] = None, switch=None) -> ctk.CTkFrame:
        outer = ctk.CTkFrame(page, fg_color=G["card"], border_color=G["card_border"], border_width=1,
                             corner_radius=16)
        outer.pack(fill="x", padx=28, pady=8)
        inner = ctk.CTkFrame(outer, fg_color="transparent")
        inner.pack(fill="x", padx=22, pady=18)
        if eyebrow:
            ctk.CTkLabel(inner, text=eyebrow, font=self.f["eyebrow"], text_color=G["text3"], anchor="w").pack(
                fill="x", pady=(0, 10))
        if title:
            head = ctk.CTkFrame(inner, fg_color="transparent")
            head.pack(fill="x", pady=(0, 12))
            if switch:
                key, value = switch
                sw = self._make_switch(head, value)
                sw.pack(side="right", anchor="n")
                self.getters[key] = lambda s=sw: bool(s.get())
            txt = ctk.CTkFrame(head, fg_color="transparent")
            txt.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(txt, text=title, font=self.f["card"], text_color=G["text"], anchor="w").pack(fill="x")
            if subtitle:
                ctk.CTkLabel(txt, text=subtitle, font=self.f["small"], text_color=G["text3"], anchor="w",
                             justify="left", wraplength=440).pack(fill="x", pady=(3, 0))
        return inner

    def _make_switch(self, parent, value) -> ctk.CTkSwitch:
        sw = ctk.CTkSwitch(parent, text="", width=46, switch_width=42, switch_height=24,
                           fg_color=G["track"], progress_color=accent_hex(),
                           button_color="#ffffff", button_hover_color="#ffffff")
        if value:
            sw.select()
        return sw

    def _hint(self, parent, text) -> None:
        if text:
            ctk.CTkLabel(parent, text=text, font=self.f["small"], text_color=G["text3"], anchor="w",
                         justify="left", wraplength=540).pack(fill="x", pady=(2, 4))

    def _slider(self, parent, key, label, lo, hi, step, fmt, value, integer=False, hint=None) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=(4, 0))
        ctk.CTkLabel(row, text=label, font=self.f["body"], text_color=G["text"], anchor="w").pack(side="left")
        val = ctk.CTkLabel(row, text=fmt(value), font=self.f["value"], text_color=accent_hex(), anchor="e")
        val.pack(side="right")
        lo_eff, hi_eff = min(lo, value), max(hi, value)  # never clip a value set in settings.json
        steps = max(1, int(round((hi_eff - lo_eff) / step)))

        def snap(v):
            v = round(lo_eff + round((v - lo_eff) / step) * step, 4)
            return int(round(v)) if integer else float(v)

        s = ctk.CTkSlider(parent, from_=lo_eff, to=hi_eff, number_of_steps=steps, height=18,
                          fg_color=G["track"], progress_color=accent_hex(), button_color="#f5f4ef",
                          button_hover_color="#ffffff", command=lambda v: val.configure(text=fmt(snap(v))))
        s.set(value)
        s.pack(fill="x", pady=(8, 10))
        self.getters[key] = lambda: snap(s.get())
        self._hint(parent, hint)

    def _switch_row(self, parent, key, label, value, hint=None) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=(4, 4))
        sw = self._make_switch(row, value)
        sw.pack(side="right")
        ctk.CTkLabel(row, text=label, font=self.f["body"], text_color=G["text"], anchor="w", justify="left",
                     wraplength=460).pack(side="left", fill="x", expand=True)
        self.getters[key] = lambda: bool(sw.get())
        self._hint(parent, hint)

    def _entry(self, parent, key, label, value, hint=None) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=(6, 6))
        ctk.CTkLabel(row, text=label, font=self.f["body"], text_color=G["text"], anchor="w").pack(side="left")
        e = ctk.CTkEntry(row, width=180, height=36, corner_radius=10, border_width=1, justify="center",
                         border_color=G["card_border"], fg_color=G["sidebar"], text_color=G["text"],
                         font=self.f["body13"])
        e.insert(0, value)
        e.pack(side="right")
        self.getters[key] = lambda: e.get().strip()
        self._hint(parent, hint)

    def _segmented(self, parent, key, label, options, value, hint=None) -> None:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=(6, 6))
        ctk.CTkLabel(row, text=label, font=self.f["body"], text_color=G["text"], anchor="w").pack(side="left")
        seg = Segmented(row, options, value if value in options else next(iter(options)), self.f)
        seg.frame.pack(side="right")
        self.getters[key] = seg.get
        self._hint(parent, hint)

    def _textbox(self, parent, key, lines, height, hint) -> None:
        self._hint(parent, hint)
        tb = ctk.CTkTextbox(parent, height=height, wrap="none", corner_radius=10, border_width=1,
                            border_color=G["card_border"], fg_color=G["sidebar"], text_color=G["text"],
                            font=self.f["body13"])
        tb.insert("1.0", "\n".join(lines))
        tb.pack(fill="x", pady=(4, 8))
        self.textboxes[key] = tb
        self.getters[key] = lambda: [ln.strip() for ln in tb.get("1.0", "end").splitlines() if ln.strip()]

    def _button(self, parent, text, command) -> None:
        ctk.CTkButton(parent, text=text, height=36, corner_radius=18, fg_color=G["control"],
                      hover_color=G["control_hover"], text_color=G["text"], font=self.f["button"],
                      command=command).pack(anchor="w", pady=(6, 2))

    # ========================================================== actions
    def show(self, key: str) -> None:
        if self.current:
            self.pages[self.current].pack_forget()
            self.nav[self.current].configure(fg_color="transparent", text_color=G["text2"], font=self.f["nav"])
        self.current = key
        self.pages[key].pack(fill="both", expand=True)
        self.nav[key].configure(fg_color=self.nav_sel, hover_color=self.nav_sel, text_color=accent_hex(),
                                font=self.f["nav_on"])
        for k, b in self.nav.items():
            if k != key:
                b.configure(hover_color=G["nav_hover"])
        self.action.configure(text=FOOTER_ACTION.get(key, "Preview break"))

    def _footer_action(self) -> None:
        if not self.save(close=False):
            return
        if self.current == "nudges":
            self.app.post(self.app.demo_nudge)
        elif self.current == "posture":
            self.app.post(self.app.play_posture)
        elif self.current == "standing":
            self.app.post(self.app.demo_standing)
        else:
            self.app.post(self.app.break_now)

    def _raise(self) -> None:
        try:
            self.win.lift()
            self.win.attributes("-topmost", True)
            self.win.after(300, lambda: self.win.attributes("-topmost", False))
            self.win.focus_force()
            self.win.update_idletasks()
            winapi.set_caption_colors(winapi.hwnd_of(self.win), G["window"], G["text"])
        except Exception:
            pass

    def _refresh(self) -> None:
        try:
            if hasattr(self, "chip"):
                self.chip.configure(text=self.app.status_line())
            if self.current == "games":
                self.diag.configure(text=self.app.context_report())
        except Exception as exc:
            log.debug("settings refresh failed: %s", exc)
        self._jobs.append(self.win.after(2000, self._refresh))

    def add_line(self, key: str, line: str) -> None:
        """A setting changed while this window is open: keep the box in step."""
        tb = self.textboxes[key]
        text = tb.get("1.0", "end").strip("\n")
        tb.delete("1.0", "end")
        tb.insert("1.0", f"{text}\n{line}".strip("\n"))

    def _check_updates(self) -> None:
        def report(text, is_error):
            try:
                self.status.configure(text=text, text_color="#e07a6b" if is_error else G["text3"])
            except Exception:
                pass  # the window was closed meanwhile
        self.app.check_updates_now(report)

    def _ask_again(self) -> None:
        self.app.ask_all_apps_again()
        self.status.configure(text="Done. Your game list stays as it is.", text_color=G["text3"])

    def _test_chime(self) -> None:
        vol = self.getters["chime_volume"]()
        self.app.sounds.volume = vol
        self.app.sounds.play("end", force=True)
        self.app.sounds.volume = self.app.cfg.chime_volume

    def collect(self) -> Config:
        data = asdict(self.app.cfg)
        for key, get in self.getters.items():
            data[key] = get()
        return Config.from_dict(data)

    def save(self, close: bool = True) -> bool:
        try:
            hotkey.normalise(self.getters["stand_hotkey"]())
        except ValueError as exc:  # say so instead of quietly falling back to the default
            self.show("standing")
            self.status.configure(text=f"Not saved: the hotkey {exc}", text_color="#e07a6b")
            return False
        try:
            self.app.apply_config(self.collect())
        except Exception as exc:
            log.exception("saving settings failed")
            self.status.configure(text=f"Could not save: {exc}", text_color="#e07a6b")
            return False
        if close:
            self.close()
        else:
            self.status.configure(text="Saved " + time.strftime("%H:%M"), text_color=G["text3"])
        return True

    def close(self) -> None:
        for j in self._jobs:
            try:
                self.win.after_cancel(j)
            except Exception:
                pass
        try:
            self.win.destroy()
        finally:
            self.app.settings_closed()
