"""The controller: owns the Tk loop, feeds the scheduler once a second and
carries out what it decides (toasts, break screen, chimes, tray, logging)."""
from __future__ import annotations

import logging
import os
import queue
import random
import time
import tkinter as tk
import webbrowser
from datetime import datetime, timedelta
from typing import List, Optional

from . import __version__, autostart, updates, winapi
from .config import Config, Paths, load_state, save_state
from .core import (BREAK, DEFERRED, PAUSED, STANDING, WARNING, Action, Context, Event, Scheduler, Timing,
                   fmt_duration)
from .detect import Detector
from .hotkey import Hotkey
from .newapps import AppWatch
from .nudges import CursorNudge
from .overlay import BreakOverlay
from .posture import PostureArrow
from .prompt import QuestionCard, ask_is_game, ask_update
from .sound import Sounds
from .stats import Stats
from .toast import Toast
from .ui_common import apply_window_icon, fmt_short, set_accent
from .watchdog import Watchdog

log = logging.getLogger(__name__)


class App:
    def __init__(self, cfg: Config, paths: Paths, *, test_mode: bool = False, relaunch_cmd=None,
                 version: str = __version__):
        self.cfg = cfg
        self.paths = paths
        self.test_mode = test_mode
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Eos")
        apply_window_icon(self.root)
        self.root.report_callback_exception = self._tk_error
        self.q: "queue.Queue" = queue.Queue()

        self.detector = Detector(cfg)
        self.sounds = Sounds(paths.sounds, cfg)
        self.stats = Stats(paths.csv, cfg.csv_logging)
        self.state = load_state(paths.state)
        self.apps = AppWatch(self.state.get("apps"))
        self.card: Optional[QuestionCard] = None   # one question at a time
        now = time.time()
        self.updater = updates.Updater(self.post, version)
        last = self.state.get("update_checked")
        last = min(last, now) if isinstance(last, (int, float)) else 0
        self.next_update_check = max(now + updates.FIRST_CHECK_S, last + updates.CHECK_EVERY_S)
        self.next_update_offer = 0.0
        self.sched = Scheduler(Timing.from_config(cfg), now)
        pu = self.state.get("pause_until")
        if isinstance(pu, (int, float)) and pu > now:
            self.sched.pause(pu, now)
            log.info("still paused from last session")
        self.prompt_i = random.randrange(max(1, len(cfg.prompts)))
        self.ctx = Context()
        self.ctx_at = 0.0
        self.overlay: Optional[BreakOverlay] = None
        self.toast: Optional[Toast] = None
        self.countdown: Optional[CursorNudge] = None
        self.sit: Optional[CursorNudge] = None
        self.posture: Optional[PostureArrow] = None
        self.settings = None
        self._locked_but_active = 0
        self._last_tray = 0.0
        self._last_debug = 0.0
        self._quitting = False
        self.watchdog = Watchdog(relaunch_cmd)
        from .tray import Tray
        self.tray = Tray(self)
        self.hotkey = Hotkey(lambda: self.post(self.toggle_standing, "hotkey"))

    # ------------------------------------------------------------------ run
    def run(self, break_now: bool = False) -> None:
        if not self.test_mode:
            autostart.sync(self.cfg.start_with_windows)
        self.tray.start()
        self.watchdog.start()
        self.root.after(8000, self._set_hotkey)  # after the hello toast, so a problem gets its own
        self.root.after(100, self._poll)
        self.root.after(1000, self._tick)
        if break_now:
            self.root.after(1500, self.break_now)
        log.info("running: work %s, break %s, idle reset %s%s", fmt_duration(self.cfg.work_minutes * 60),
                 fmt_short(self.cfg.break_seconds), fmt_duration(self.cfg.idle_threshold_minutes * 60),
                 " [TEST MODE]" if self.test_mode else "")
        self.root.after(800, self._hello)
        self.root.after(30_000, updates.clean_up)  # by then the setup that started us has closed
        try:
            self.root.mainloop()
        finally:
            self._cleanup()

    def _hello(self) -> None:
        title = "Eos is running" + (" (test mode)" if self.test_mode else "")
        updating_to = self.state.pop("updating_to", None)
        if updating_to:  # we were restarted by an update
            save_state(self.paths.state, self.state)
            done = not updates.newer(updating_to, __version__)
            title = f"Eos updated to {updating_to}" if done else "The update didn't go through"
            log.info("update to %s: %s", updating_to, "done" if done else f"failed, still on {__version__}")
        self._info_toast(title, f"Next break in {fmt_duration(self.sched.seconds_until_due(time.time()))}. "
                         "Find me in the tray (^ next to the clock).", 6)

    def post(self, fn, *args) -> None:
        """Thread-safe: run fn(*args) on the Tk thread (used by the tray)."""
        self.q.put((fn, args))

    def _poll(self) -> None:
        try:
            while True:
                fn, args = self.q.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    log.exception("command %s failed", getattr(fn, "__name__", fn))
        except queue.Empty:
            pass
        if not self._quitting:
            self.root.after(100, self._poll)

    def _tk_error(self, exc, val, tb) -> None:
        log.error("unhandled Tk callback error", exc_info=(exc, val, tb))
        if self.overlay is not None:
            log.error("closing break screen because of the error")
            try:
                self.overlay.finish("error", fade=False)
            except Exception:
                self.overlay.destroy_now()
                self._break_done("error")

    # ----------------------------------------------------------------- tick
    def _tick(self) -> None:
        try:
            self._tick_inner()
        except Exception:
            log.exception("tick failed")
        finally:
            if not self._quitting:
                self.root.after(1000, self._tick)

    def _tick_inner(self) -> None:
        now = time.time()
        self.watchdog.beat(now)
        idle = winapi.idle_seconds()
        phase = self.sched.phase

        if phase not in (BREAK, PAUSED):
            near = (phase in (WARNING, DEFERRED)
                    or self.sched.seconds_until_due(now) < self.sched.t.warn_s + 60)
            if now - self.ctx_at >= (2 if near else 5):
                self.ctx = self.detector.detect()
                self.ctx_at = now

        locked = winapi.is_session_locked() or self.ctx.details.get("quns") == 1
        # Guard against a false "locked" reading: you can't be typing on a locked PC for 5 s.
        if locked and idle < 2:
            self._locked_but_active += 1
            if self._locked_but_active >= 5:
                if self._locked_but_active == 5:
                    log.warning("lock check says locked but input is active; ignoring it")
                locked = False
        elif not locked:
            self._locked_but_active = 0

        acts, evs = self.sched.tick(now, idle, locked, self.ctx)
        self._handle(evs, acts)
        if self.ctx_at == now:  # just looked at what's in front
            ok = self._good_moment(idle, locked)
            self._watch_updates(now, ok)
            self._watch_apps(now, ok)

        if now - self._last_debug >= 10:
            self._last_debug = now
            log.debug("idle=%.0fs locked=%s ctx=[%s] phase=%s due_in=%.0fs sit=%.0fs",
                      idle, locked, self.ctx.describe(), self.sched.phase,
                      self.sched.seconds_until_due(now), self.sched.sit_seconds(now))
        if now - self._last_tray >= 10:
            self._last_tray = now
            self.tray.refresh()

    def _handle(self, evs: List[Event], acts: List[Action]) -> None:
        for e in evs:
            log.info("event: %s (duration %.0fs, sat %s) %s", e.kind, e.duration_s,
                     fmt_duration(e.sat_for_s), e.detail)
            self.stats.record(e)
        for a in acts:
            if a.kind == "warn":
                self._show_warning(a.seconds)
            elif a.kind == "cancel_warn":
                self._close_toast("warn")
            elif a.kind == "break":
                self._start_break()
            elif a.kind == "nudge":
                self._soft_nudge(a.ctx or self.ctx)
            elif a.kind in ("sit_nudge", "stand_nudge"):
                self._time_nudge(a.kind, a.seconds)
            elif a.kind == "stand_over":
                self._stand_over(a.seconds, a.ctx or self.ctx)
            elif a.kind == "posture":
                self.play_posture(scheduled=True)
            elif a.kind == "state":
                self.tray.refresh()

    # ------------------------------------------------------- question cards
    def _card_open(self) -> bool:
        return self.card is not None and not self.card.closed

    def _good_moment(self, idle: float, locked: bool) -> bool:
        """For a question card: not over a full-screen app, in a call, or while you're away."""
        return (self.ctx.kind != "call" and not self.ctx.exclusive_fullscreen
                and not self.ctx.details.get("fg_fullscreen") and not locked and idle < 20
                and self.sched.phase not in (BREAK, WARNING, PAUSED)
                and not self._floating_busy() and not self._card_open())

    # --------------------------------------------------------------- updates
    def _watch_updates(self, now: float, ok: bool) -> None:
        """Once a day: look for a new version, and offer it at a good moment."""
        if not self.cfg.check_updates or self.test_mode or not updates.can_install():
            return
        if now >= self.next_update_check:
            self.next_update_check = now + updates.RETRY_S
            self.updater.check(self._update_checked)
        if ok and self.ctx.normal and self.updater.available and not self.updater.busy \
                and now >= self.next_update_offer:
            self._offer_update()

    def _update_checked(self, rel, error: str) -> None:
        if not error:
            now = time.time()
            self.next_update_check = now + updates.CHECK_EVERY_S
            self.state["update_checked"] = now
            save_state(self.paths.state, self.state)
        self.tray.refresh()

    def check_updates_now(self, report) -> None:
        """The button in Settings. report(text, is_error) shows the outcome there."""
        def done(rel, error):
            self._update_checked(rel, error)
            if error:
                report(error, True)
            elif rel is None:
                report(f"Eos {self.updater.current} is the latest version.", False)
            else:
                report(f"Eos {rel.version} is available.", False)
                if not self._card_open() and self.overlay is None:
                    self._offer_update()
        if self.updater.check(done):
            report("Checking…", False)

    def _offer_update(self) -> None:
        self.next_update_offer = time.time() + updates.CHECK_EVERY_S  # "Later" means tomorrow
        try:
            self.card = ask_update(self.root, self.updater.available.version,
                                   lambda a: self.install_update() if a else None)
        except Exception:
            log.exception("could not offer the update")

    def install_update(self) -> None:
        """The card's Update button and the tray item."""
        rel = self.updater.available
        if rel is None:
            return
        if not updates.can_install():
            webbrowser.open(updates.PAGE_URL)
        elif self.updater.fetch(self._update_downloaded):
            self._info_toast(f"Downloading Eos {rel.version}", "Eos restarts by itself in a moment.", 60)

    def _update_downloaded(self, setup, error: str) -> None:
        if not error and self.overlay is not None:
            self.root.after(2000, self._update_downloaded, setup, error)  # let the break finish
            return
        if not error:
            self.state["updating_to"] = self.updater.available.version
            save_state(self.paths.state, self.state)
            try:
                updates.start_setup(setup)
                log.info("update: %s started", setup)
                self.quit()
                return
            except Exception as exc:
                log.exception("could not start the installer")
                self.state.pop("updating_to", None)
                save_state(self.paths.state, self.state)
                error = str(exc) if isinstance(exc, updates.UpdateError) else "Windows didn't let the installer start."
        log.warning("update failed: %s", error)
        self._info_toast("The update didn't work", f"{error} Eos keeps running as it is. You can try again from the "
                         "tray menu.", 10)

    def update_label(self) -> str:
        rel = self.updater.available
        return f"Update to Eos {rel.version}" if rel else ""

    # -------------------------------------------------------------- new apps
    def _watch_apps(self, now: float, ok: bool) -> None:
        d = self.ctx.details
        exe = d.get("fg_process") or ""
        if not self.cfg.ask_new_apps or d.get("fg_own"):
            exe = ""
        ok = ok and not self._card_open()
        if self.apps.feed(now, exe, d.get("fg_path") or "", self.cfg.game_processes + self.cfg.ignore_processes, ok):
            try:
                self.card = ask_is_game(self.root, exe, lambda a, e=exe: self._app_answered(e, a))
            except Exception:
                log.exception("could not ask about %s", exe)

    def _app_answered(self, exe: str, game: Optional[bool]) -> None:
        log.info("%s: %s", exe, {True: "a game", False: "not a game", None: "no answer"}[game])
        self.apps.answered(exe, game)
        self._save_apps()
        if game:
            games = self.cfg.game_processes + [exe]
            self.apply_config(Config.from_dict({**self.cfg.to_dict(), "game_processes": games}))
            if self.settings is not None:  # its Save would otherwise bring the old list back
                self.settings.add_line("game_processes", exe)
            self._info_toast("Added to your games", f"{exe} gets the corner nudge from now on. "
                             "The list is in Settings, Games & calls.", 6)

    def ask_all_apps_again(self) -> None:
        self.apps.forget()
        self._save_apps()

    def _save_apps(self) -> None:
        self.state["apps"] = self.apps.to_dict()
        save_state(self.paths.state, self.state)

    # --------------------------------------------------------- notifications
    def _show_toast(self, **kw) -> None:
        self._close_toast()
        try:
            self.toast = Toast(self.root, sensitivity=self.cfg.shake_sensitivity, **kw)
        except Exception:
            log.exception("could not show toast")
            self.toast = None

    def _close_toast(self, kind: Optional[str] = None) -> None:
        if self.toast is not None and (kind is None or self.toast.kind == kind):
            self.toast.close()
            self.toast = None
        if kind in (None, "warn"):
            self._close_countdown()

    def _close_countdown(self, fade: bool = True) -> None:
        if self.countdown is not None:
            self.countdown.close(fade=fade)
            self.countdown = None

    def _floating_busy(self) -> bool:
        """Something already on screen that a new nudge would pile onto."""
        alive = lambda o: o is not None and not o.closed  # noqa: E731
        return (self.overlay is not None or alive(self.countdown) or alive(self.sit)
                or alive(self.posture) or (alive(self.toast) and self.toast.kind == "warn"))

    def _info_toast(self, title: str, body: str, seconds: float = 5) -> None:
        if self.overlay is None:
            self._show_toast(title=title, body=body, seconds=seconds, kind="info")

    def _show_warning(self, seconds: float) -> None:
        self.sounds.play("warn")
        log.info("pre-break heads-up (%.0f s, %s)", seconds, self.cfg.warning_style)
        if self.sit is not None:
            self.sit.close(fade=False)
        if self.cfg.warning_style == "cursor":
            self._close_toast()
            self.countdown = CursorNudge(self.root, kind="countdown", seconds=seconds,
                                         sensitivity=self.cfg.shake_sensitivity)
            if not self.countdown.closed:
                return
            log.warning("cursor countdown unavailable; using the corner toast")
        self._show_toast(title="", countdown_title="Break in {s} s", kind="warn", seconds=seconds,
                         body="Finish what you're doing, then stand up.")

    def _time_nudge(self, kind: str, spent_s: float) -> None:
        """"20 min since you stood" / "20 min standing"."""
        if self._floating_busy():
            log.info("%s postponed (something else is on screen)", kind)
            self.sched.retry_ambient(kind, time.time())
            return
        self.sit = CursorNudge(self.root, kind="stand" if kind == "stand_nudge" else "sit",
                               minutes=max(1, int(spent_s // 60)),
                               duration=self.cfg.sit_nudge_seconds, sensitivity=self.cfg.shake_sensitivity)

    def _stand_over(self, stood_s: float, ctx: Context) -> None:
        """Standing time is up: a cursor nudge, or the corner nudge in a game or call."""
        self.sounds.play("nudge")
        minutes = max(1, int(round(stood_s / 60)))
        if ctx.exclusive_fullscreen:
            log.info("standing nudge: chime only (exclusive full screen)")
            return
        if ctx.normal and self.overlay is None:
            self._close_ambient()
            self.sit = CursorNudge(self.root, kind="stand_over", minutes=minutes,
                                   duration=max(20, self.cfg.sit_nudge_seconds),
                                   sensitivity=self.cfg.shake_sensitivity)
            if not self.sit.closed:
                return
        self._show_toast(title=f"{minutes} min standing", kind="nudge", seconds=self.cfg.soft_nudge_seconds,
                         body="Switch position or walk a bit. The sitting timer is running again.")

    def _close_ambient(self) -> None:
        for o in (self.sit, self.countdown):
            if o is not None:
                o.close(fade=False)
        if self.posture is not None:
            self.posture.close()

    def play_posture(self, scheduled: bool = False) -> None:
        if self._floating_busy():
            log.info("posture reminder postponed (something else is on screen)")
            if scheduled:
                self.sched.retry_ambient("posture", time.time())
            return
        self.posture = PostureArrow(self.root)

    def demo_standing(self) -> None:
        """From settings: what you'll see when standing time is up."""
        if not self._floating_busy():
            self.sit = CursorNudge(self.root, kind="stand_over", minutes=max(1, int(self.cfg.stand_minutes)),
                                   duration=12, sensitivity=self.cfg.shake_sensitivity)

    def demo_nudge(self) -> None:
        """From settings: show a 12-second countdown nudge that isn't tied to the timer."""
        if self.countdown is None or self.countdown.closed:
            self.countdown = CursorNudge(self.root, kind="countdown", seconds=12,
                                         sensitivity=self.cfg.shake_sensitivity)

    def _soft_nudge(self, ctx: Context) -> None:
        log.info("soft nudge (%s)", ctx.describe())
        self.sounds.play("nudge")
        if ctx.exclusive_fullscreen:
            log.info("soft nudge: chime only (exclusive full screen)")
            return
        why = "you're gaming" if ctx.kind == "game" else "you're in a call" if ctx.kind == "call" else ctx.reason
        self._show_toast(title="Time to stand up", kind="nudge", seconds=self.cfg.soft_nudge_seconds,
                         body=f"When you can, get up and move for {fmt_short(self.cfg.break_seconds)}. "
                              f"(Soft reminder because {why}.)")

    # ---------------------------------------------------------------- breaks
    def _next_prompt(self) -> str:
        prompts = self.cfg.prompts or ["Stand up and walk"]
        self.prompt_i = (self.prompt_i + 1) % len(prompts)
        return prompts[self.prompt_i]

    def _start_break(self) -> None:
        self._close_toast()
        if self.card is not None:
            self.card.close()
        self._close_countdown(fade=False)
        for o in (self.sit, self.posture):
            if o is not None:
                o.close() if isinstance(o, PostureArrow) else o.close(fade=False)
        if self.overlay is not None:
            return
        try:
            self.overlay = BreakOverlay(
                self.root, break_s=self.cfg.break_seconds, prompt=self._next_prompt(),
                snoozes_left=self.sched.snoozes_left, snooze_s=self.cfg.snooze_minutes * 60,
                next_work_s=self.cfg.work_minutes * 60, on_done=self._break_done,
                on_chime=lambda: self.sounds.play("end"), call_check=self._call_check)
            self.watchdog.overlay_open(time.time() + self.cfg.break_seconds + 60 + 25)
        except Exception:
            log.exception("could not show the break screen; falling back to a reminder toast")
            self.overlay = None
            self._handle(self.sched.on_break_end("error", time.time()), [])
            self._soft_nudge(Context("normal", "the break screen failed to open"))
        self.tray.refresh()

    def _call_check(self) -> Optional[str]:
        ctx = self.detector.detect(during_break=True)
        return ctx.reason if ctx.kind == "call" else None

    def _break_done(self, result: str) -> None:
        self.overlay = None
        self.watchdog.overlay_closed()
        self._handle(self.sched.on_break_end(result, time.time()), [])
        self.tray.refresh()
        if result == "standing":
            self._standing_toast()

    # ----------------------------------------------------------- tray actions
    def break_now(self) -> None:
        if self.overlay is None:
            self._handle([], self.sched.force_break(time.time()))

    def pause_for(self, minutes: float) -> None:
        self._pause(time.time() + minutes * 60)

    def pause_until_tomorrow(self) -> None:
        now = datetime.now()
        target = now.replace(hour=4, minute=0, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        self._pause(target.timestamp())

    def _pause(self, until: float) -> None:
        self._handle([], self.sched.pause(until, time.time()))
        self.state["pause_until"] = until
        save_state(self.paths.state, self.state)
        log.info("paused until %s", time.strftime("%a %H:%M", time.localtime(until)))
        self._info_toast("Paused", self.sched.status(time.time()) + ". Resume from the tray any time.", 4)

    def resume(self) -> None:
        self._handle([], self.sched.resume(time.time()))
        self.state.pop("pause_until", None)
        save_state(self.paths.state, self.state)
        log.info("resumed")
        self._info_toast("Resumed", self.sched.status(time.time()) + ".", 4)

    def toggle_standing(self, how: str = "") -> None:
        """Tray item and hotkey: "I'm standing" / "I'm sitting again"."""
        now = time.time()
        if self.sched.phase == BREAK:
            log.info("standing toggle ignored: a break is on screen")
            return
        # Look again right now: a toast could minimise an exclusive full-screen game.
        self.ctx, self.ctx_at = self.detector.detect(), now
        if self.sched.phase == STANDING:
            acts, evs = self.sched.stop_standing(now, how)
            carried_on = evs[0].kind == "stand_cancelled"
            chime = "warn"
        else:
            if self.sched.phase == PAUSED:  # you're clearly back
                self.state.pop("pause_until", None)
                save_state(self.paths.state, self.state)
            acts, evs = self.sched.start_standing(now, how)
            carried_on = False
            chime = "end"
        self._handle(evs, acts)
        if self.sit is not None:
            self.sit.close(fade=False)  # "20 min since you stood" is no longer true
        if self.ctx.exclusive_fullscreen:
            self.sounds.play(chime)  # rising chime = on, single note = off
            return
        if self.sched.phase == STANDING:
            self._standing_toast()
        elif carried_on:
            self._info_toast("Standing mode off", "That was quick, so your sitting time carries on as before.", 4)
        else:
            left = fmt_duration(self.sched.seconds_until_due(time.time()))
            self._info_toast("Standing mode off", f"Next break in {left}.", 4)

    def _standing_toast(self) -> None:
        left = fmt_duration(self.sched.seconds_until_due(time.time()))
        combo = self.cfg.stand_hotkey
        off = f"{combo} or the tray" if combo else "the tray"
        self._info_toast("Standing mode on", f"I'll nudge you to change position in {left}. "
                         f"Sitting down before that? Switch it off with {off}.", 6)

    def _set_hotkey(self) -> None:
        combo = self.cfg.stand_hotkey
        if not self._quitting and not self.hotkey.set(combo):
            self._info_toast("Hotkey not available", f"{combo} is already used by another program. Pick another "
                             "one in Settings, Standing. The tray menu works too.", 10)

    def set_game_mode(self, mode: str) -> None:
        cfg = Config.from_dict({**self.cfg.to_dict(), "game_mode": mode})
        self.apply_config(cfg)

    def open_settings(self) -> None:
        if self.settings is not None:
            try:
                self.settings.win.lift()
                self.settings.win.focus_force()
                return
            except Exception:
                self.settings = None
        try:
            from .settings_ui import SettingsWindow
            self.settings = SettingsWindow(self.root, self)
        except Exception:
            log.exception("could not open settings")
            winapi.message_box("Could not open settings. Details are in eos.log.\n\n"
                               f"Settings file: {self.paths.settings}")

    def settings_closed(self) -> None:
        self.settings = None

    def open_data_folder(self) -> None:
        try:
            os.startfile(str(self.paths.root))  # type: ignore[attr-defined]
        except AttributeError:
            log.info("data folder: %s", self.paths.root)
        except OSError:
            log.exception("could not open data folder")

    def apply_config(self, new: Config) -> None:
        old = self.cfg
        self.cfg = new
        new.save(self.paths.settings)
        self.detector.update(new)
        self.sounds.update(new)
        set_accent(new.accent_color)
        self.stats.enabled = new.csv_logging
        self.sched.update_timing(Timing.from_config(new), time.time())
        if new.stand_hotkey != old.stand_hotkey:
            self._set_hotkey()
        if new.debug_logging != old.debug_logging:
            logging.getLogger().setLevel(logging.DEBUG if new.debug_logging else logging.INFO)
        if self.test_mode:
            if new.start_with_windows != old.start_with_windows:
                log.info("test mode: not touching start-with-Windows")
        else:
            autostart.sync(new.start_with_windows)
        changed = [k for k, v in new.to_dict().items() if old.to_dict().get(k) != v]
        log.info("settings saved; changed: %s", ", ".join(changed) or "nothing")
        self.ctx_at = 0.0
        self.tray.refresh()

    def quit(self) -> None:
        log.info("quit requested")
        self._quitting = True
        self._handle(self.sched.stop_standing(time.time(), "quit")[1], [])
        self.hotkey.stop()
        if self.overlay is not None:
            self.overlay.destroy_now()
            self.overlay = None
        for o in (self.countdown, self.sit, self.toast):
            if o is not None:
                o.close() if isinstance(o, Toast) else o.close(fade=False)
        if self.posture is not None:
            self.posture.close()
        self.root.quit()

    def _cleanup(self) -> None:
        self.watchdog.overlay_closed()
        self.tray.stop()
        try:
            self.root.destroy()
        except Exception:
            pass

    # -------------------------------------------------------- tray read-outs
    def status_line(self) -> str:
        return self.sched.status(time.time())

    def summary_lines(self):
        now = time.time()
        return self.stats.summary(self.sched.sit_seconds(now),
                                  now - self.sched.stand_start if self.is_standing() else 0.0)

    def is_standing(self) -> bool:
        return self.sched.phase == STANDING

    def standing_label(self) -> str:
        combo = self.cfg.stand_hotkey
        return "Standing mode" + (f" ({combo})" if combo else "")

    def is_paused(self) -> bool:
        return self.sched.phase == PAUSED

    def icon_state(self) -> str:
        return {PAUSED: "paused", DEFERRED: "deferred", BREAK: "break",
                STANDING: "standing"}.get(self.sched.phase, "normal")

    def context_report(self) -> str:
        ctx = self.detector.detect()
        d = ctx.details
        lines = [
            f"Result: {ctx.describe()}",
            f"Foreground: {d.get('fg_process') or '-'}"
            f"{' (this app)' if d.get('fg_own') else ''}  full screen: {d.get('fg_fullscreen')}",
            f"Mic/camera in use: {d.get('mic_cam') or 'no'}",
            f"Screen kept awake by an app: {d.get('display_required')}   "
            f"notification state: {d.get('quns')}",
            f"Idle: {winapi.idle_seconds():.0f} s   status: {self.status_line()}",
        ]
        return "\n".join(lines)
