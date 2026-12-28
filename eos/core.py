"""Break scheduling: the whole decision logic as a pure state machine.

No Windows, GUI or clock calls in here: the controller feeds in the current
time, idle seconds, lock state and detected context once per second and gets
back a list of Actions (things to show) and Events (things to log). That makes
it fully unit-testable (see tests/test_core.py).

Phases
  working   sitting; counting toward the next break
  warning   pre-break toast is showing
  break     full-screen break screen is up (the overlay calls on_break_end)
  deferred  break is due but you're gaming / in a call: soft nudges only,
            the real break follows once that ends
  paused    paused from the tray
  standing  you said you're standing (tray or hotkey): the sitting clock is off and
            a standing clock runs instead. It always ends by itself.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

log = logging.getLogger(__name__)

WORKING, WARNING, BREAK, DEFERRED, PAUSED = "working", "warning", "break", "deferred", "paused"
STANDING = "standing"


@dataclass
class Context:
    """What the computer is being used for right now (from detect.py)."""
    kind: str = "normal"                # "normal" | "game" | "call"
    reason: str = ""                    # human readable, e.g. "microphone in use by Teams"
    exclusive_fullscreen: bool = False  # true D3D exclusive full screen: don't even show a toast
    display_required: bool = False      # some app (video, game) is keeping the screen awake
    details: dict = field(default_factory=dict)

    @property
    def normal(self) -> bool:
        return self.kind == "normal"

    def describe(self) -> str:
        return "normal" if self.normal else f"{self.kind}: {self.reason}"


@dataclass
class Timing:
    work_s: float = 35 * 60
    break_s: float = 90
    warn_s: float = 30             # 0 = no pre-break warning
    snooze_s: float = 300
    max_snoozes: int = 2
    idle_threshold_s: float = 180  # idle this long = natural break, timer resets
    nudge_repeat_s: float = 600
    game_mode: str = "soft"        # soft | off
    call_mode: str = "soft"        # soft | pause
    ignore_idle_when_display_required: bool = True
    short_away_s: float = 60       # returning after this much idle postpones an imminent break
    return_grace_s: float = 120    # ...to at least this long after you're back
    away_window_s: float = 300     # this close to the due time, being away for break_s counts as the break
    idle_hold_s: float = 20        # don't start a break while you've been idle this long (you're probably away)
    sleep_gap_s: float = 30        # a tick gap this long means the PC slept
    leave_deferred_after_s: float = 10  # context must be normal this long before the postponed break starts
    sit_nudge_s: float = 20 * 60   # first "X min since you stood" nudge (0 = off)
    sit_repeat_s: float = 10 * 60  # ...then again every
    posture_s: float = 15 * 60     # posture arrow interval (0 = off), sitting or standing
    stand_s: float = 45 * 60       # standing mode ends itself (with a nudge) after this long
    stand_undo_s: float = 60       # switched off again within this: a mis-press, the sitting clock carries on

    @classmethod
    def from_config(cls, cfg) -> "Timing":
        return cls(
            work_s=cfg.work_minutes * 60,
            break_s=cfg.break_seconds,
            warn_s=cfg.warning_seconds if cfg.warning_enabled else 0,
            snooze_s=cfg.snooze_minutes * 60,
            max_snoozes=cfg.max_snoozes,
            idle_threshold_s=cfg.idle_threshold_minutes * 60,
            nudge_repeat_s=cfg.nudge_repeat_minutes * 60,
            game_mode=cfg.game_mode,
            call_mode=cfg.call_mode,
            ignore_idle_when_display_required=cfg.ignore_idle_when_display_required,
            short_away_s=cfg.short_away_seconds,
            return_grace_s=cfg.return_grace_seconds,
            away_window_s=cfg.away_window_seconds,
            sit_nudge_s=cfg.sit_nudge_minutes * 60 if cfg.sit_nudge_enabled else 0,
            sit_repeat_s=cfg.sit_nudge_repeat_minutes * 60,
            posture_s=cfg.posture_minutes * 60 if cfg.posture_enabled else 0,
            stand_s=cfg.stand_minutes * 60,
        )


@dataclass
class Action:
    kind: str                 # warn | cancel_warn | break | nudge | state | sit_nudge | posture
    #                           | stand_nudge (still standing) | stand_over (standing time is up)
    seconds: float = 0.0
    ctx: Optional[Context] = None


@dataclass
class Event:
    kind: str                 # break_taken | break_skipped | break_snoozed | idle_reset | soft_nudge
    #                           | stand_start | stand_end | ...
    duration_s: float = 0.0
    sat_for_s: float = 0.0
    detail: str = ""


Result = Tuple[List[Action], List[Event]]


def fmt_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{(seconds + 30) // 60} min"
    h, m = divmod((seconds + 30) // 60, 60)
    return f"{h} h {m:02d} min"


class Scheduler:
    def __init__(self, timing: Timing, now: float):
        self.t = timing
        self.phase = WORKING
        self.sit_start = now
        self.due_at = now + timing.work_s
        self.snoozes_used = 0
        self.warned = False
        self.pause_until: Optional[float] = None
        self.last_tick = now
        self.lock_since: Optional[float] = None
        self.away = False
        self.prev_idle = 0.0
        self.break_started: Optional[float] = None
        self.defer_reason = ""
        self.next_nudge: Optional[float] = None
        self.normal_since: Optional[float] = None
        self.next_sit_at = timing.sit_nudge_s          # in seconds of sitting
        self.next_posture = now + timing.posture_s     # absolute time
        self.stand_start = now
        self._before_stand: Optional[dict] = None      # the sitting clock, in case standing was a mis-press
        self._pending: List[Event] = []                # events from commands, handed out on the next tick

    # ------------------------------------------------------------ queries
    @property
    def snoozes_left(self) -> int:
        return max(0, self.t.max_snoozes - self.snoozes_used)

    @property
    def stand_due(self) -> float:
        return self.stand_start + self.t.stand_s

    def seconds_until_due(self, now: float) -> float:
        """Until the next break, or until standing time is up."""
        return (self.stand_due if self.phase == STANDING else self.due_at) - now

    def sit_seconds(self, now: float) -> float:
        if self.away or self.phase in (BREAK, PAUSED, STANDING):
            return 0.0
        return max(0.0, now - self.sit_start)

    def status(self, now: float) -> str:
        if self.phase == PAUSED:
            if self.pause_until:
                return "Paused until " + time.strftime("%a %H:%M", time.localtime(self.pause_until))
            return "Paused"
        if self.phase == BREAK:
            return "On a break"
        if self.phase == DEFERRED:
            return f"Break overdue ({self.defer_reason})"
        if self.phase == STANDING:
            return f"Standing, {fmt_duration(self.stand_due - now)} left"
        if self.away:
            return "Away, timer reset"
        rem = self.due_at - now
        if rem <= 0:
            return "Break due (waiting for you)"
        return f"Next break in {fmt_duration(rem)}"

    # -------------------------------------------------------------- tick
    def tick(self, now: float, idle_s: float, locked: bool, ctx: Context) -> Result:
        acts: List[Action] = []
        evs: List[Event] = self._pending
        self._pending = []
        gap = now - self.last_tick
        self.last_tick = now
        slept = gap > self.t.sleep_gap_s

        if locked:
            if self.lock_since is None:
                self.lock_since = now
        else:
            self.lock_since = None

        # Effective idle: how long you've plausibly been away from the desk.
        idle, why = max(0.0, idle_s), "idle"
        if ctx.kind == "call":
            idle = 0.0  # listening in a call is still sitting
        elif ctx.display_required and self.t.ignore_idle_when_display_required:
            idle = 0.0  # watching a video / playing with a gamepad is still sitting
        if self.lock_since is not None and now - self.lock_since > idle:
            idle, why = now - self.lock_since, "locked"
        if slept and gap > idle:
            idle, why = gap, "sleep"

        prev_idle, self.prev_idle = self.prev_idle, idle

        if self.phase == PAUSED:
            if self.pause_until is not None and now >= self.pause_until:
                log.info("pause ended")
                self.pause_until = None
                self._reset(now)
                acts.append(Action("state"))
            return acts, evs
        if self.phase == BREAK:
            return acts, evs

        # ---- natural breaks (being away from the PC) ----
        pending = self.phase != STANDING and (
            self.phase in (WARNING, DEFERRED) or now >= self.due_at - self.t.away_window_s)
        need = self.t.idle_threshold_s
        if pending and ctx.kind != "game":
            need = min(need, self.t.break_s)
        if idle >= need:
            if not self.away:
                self.away = True
                sat = max(0.0, (now - idle) - self.sit_start)
                if self.phase == STANDING:
                    evs.append(self._stand_event(now - idle, why))
                    sat = 0.0
                detail = why + (" (break was due)" if pending else "")
                evs.append(Event("idle_reset", idle, sat, detail))
                log.info("natural break detected (%s, %.0f s): timer reset", detail, idle)
                if self.phase == WARNING:
                    acts.append(Action("cancel_warn"))
                self.phase = WORKING
                acts.append(Action("state"))
            self._reset(now)  # keep the sit clock at zero while you're away
            return acts, evs
        if self.away:
            self.away = False
            log.info("you're back; next break in %s", fmt_duration(self.due_at - now))
            acts.append(Action("state"))
        elif (prev_idle >= self.t.short_away_s and idle < prev_idle
              and self.phase in (WORKING, WARNING) and self.due_at < now + self.t.return_grace_s):
            if self.phase == WARNING:
                acts.append(Action("cancel_warn"))
                self.phase = WORKING
            self.due_at = now + self.t.return_grace_s
            self.warned = False
            log.info("back after %.0f s away; break postponed %s so it doesn't hit you at the door",
                     prev_idle, fmt_duration(self.t.return_grace_s))

        if self.phase == DEFERRED:
            self._tick_deferred(now, idle, ctx, acts, evs)
            return acts, evs

        if self.phase == STANDING:
            self._tick_standing(now, idle, ctx, acts, evs)
            return acts, evs

        if self.phase == WARNING and not ctx.normal:
            log.info("warning cancelled, context is now %s", ctx.describe())
            acts.append(Action("cancel_warn"))
            self.phase = WORKING  # warned stays True: the soft path takes over at the due time

        if now >= self.due_at:
            self._due(now, idle, ctx, acts, evs)
        elif (self.phase == WORKING and not self.warned and self.t.warn_s > 0
              and now >= self.due_at - self.t.warn_s and ctx.normal and idle < self.t.idle_hold_s):
            self.warned = True
            self.phase = WARNING
            acts.append(Action("warn", seconds=self.due_at - now))
        self._ambient(now, idle, ctx, acts)
        return acts, evs

    def _ambient(self, now, idle, ctx, acts) -> None:
        """Time notes and posture reminders: only during normal work, sitting or standing."""
        if self.phase not in (WORKING, STANDING) or self.away or not ctx.normal or idle >= self.t.idle_hold_s:
            return
        if self.seconds_until_due(now) <= self.t.warn_s + 20:
            return  # the break heads-up (or the end of standing) is about to come; don't pile on
        spent = now - self._stretch_start()
        fired = False
        if self.t.sit_nudge_s > 0 and spent >= self.next_sit_at:
            acts.append(Action("stand_nudge" if self.phase == STANDING else "sit_nudge", seconds=spent))
            self.next_sit_at = spent + max(30.0, self.t.sit_repeat_s)
            fired = True
        if self.t.posture_s > 0 and now >= self.next_posture:
            if fired:
                self.next_posture = now + 20  # never two things at once
            else:
                acts.append(Action("posture"))
                self.next_posture = now + self.t.posture_s

    def _stretch_start(self) -> float:
        """When the current sitting or standing stretch began."""
        return self.stand_start if self.phase == STANDING else self.sit_start

    # ---------------------------------------------------------- standing
    def _tick_standing(self, now, idle, ctx, acts, evs) -> None:
        if now < self.stand_due:
            self._ambient(now, idle, ctx, acts)
            return
        if idle >= self.t.idle_hold_s:
            return  # you wouldn't see the nudge; wait until you're back (or it becomes a natural break)
        stood = now - self.stand_start
        evs.append(self._stand_event(now, "time is up"))
        if ctx.normal or self._mode_for(ctx) == "soft":
            acts.append(Action("stand_over", seconds=stood, ctx=ctx))
        self._reset(now)
        acts.append(Action("state"))
        log.info("standing time is up after %s; back to the sitting timer", fmt_duration(stood))

    def _stand_event(self, end: float, why: str) -> Event:
        return Event("stand_end", max(0.0, end - self.stand_start), 0.0, why)

    def start_standing(self, now: float, how: str = "") -> Result:
        """You stood up and carry on working. Not possible while the break screen is up."""
        if self.phase in (BREAK, STANDING):
            return [], []
        acts: List[Action] = []
        if self.phase == WARNING:
            acts.append(Action("cancel_warn"))
        ev = self._enter_standing(now, self.sit_seconds(now), how)
        acts.append(Action("state"))
        return acts, [ev]

    def _enter_standing(self, now: float, sat: float, how: str) -> Event:
        before = None if self.phase == PAUSED or self.away else dict(
            sit_start=self.sit_start, due_at=self.due_at, snoozes_used=self.snoozes_used,
            next_sit_at=self.next_sit_at, next_posture=self.next_posture)
        self._reset(now)
        self._before_stand = before
        self.pause_until = None
        self.away = False
        self.phase = STANDING
        self.stand_start = now
        return Event("stand_start", 0.0, sat, how)

    def stop_standing(self, now: float, how: str = "") -> Result:
        """You sat down again: a full sitting timer starts, unless standing was only a mis-press."""
        if self.phase != STANDING:
            return [], []
        ev = self._stand_event(now, how)
        before = self._before_stand
        self._reset(now)
        if before and ev.duration_s < self.t.stand_undo_s:
            ev.kind = "stand_cancelled"
            for name, value in before.items():
                setattr(self, name, value)
            log.info("standing mode was on for only %.0f s: the sitting timer carries on", ev.duration_s)
        return [Action("state")], [ev]

    def _leave_standing(self, now: float, why: str) -> None:
        """Another command takes over; the event goes out with the next tick."""
        if self.phase == STANDING:
            self._pending.append(self._stand_event(now, why))
            self._reset(now)

    def _due(self, now, idle, ctx, acts, evs) -> None:
        if idle >= self.t.idle_hold_s:
            return  # you look away already; staying away will count as the break
        if ctx.normal:
            if self.t.warn_s > 0 and not self.warned:
                self.warned = True
                self.phase = WARNING
                self.due_at = now + self.t.warn_s
                acts.append(Action("warn", seconds=self.t.warn_s))
                return
            self._begin_break(now, acts)
        else:
            self._defer(now, ctx, acts, evs)

    def _defer(self, now, ctx, acts, evs) -> None:
        if self.phase == WARNING:
            acts.append(Action("cancel_warn"))
        self.phase = DEFERRED
        self.defer_reason = ctx.reason or ctx.kind
        self.normal_since = None
        self.next_nudge = None
        log.info("break due but %s: deferring", ctx.describe())
        self._maybe_nudge(now, ctx, acts, evs)
        acts.append(Action("state"))

    def _mode_for(self, ctx: Context) -> str:
        return self.t.game_mode if ctx.kind == "game" else self.t.call_mode

    def _maybe_nudge(self, now, ctx, acts, evs) -> None:
        if self._mode_for(ctx) != "soft":
            self.next_nudge = None
            return
        if self.next_nudge is None or now >= self.next_nudge:
            acts.append(Action("nudge", ctx=ctx))
            evs.append(Event("soft_nudge", 0, max(0.0, now - self.sit_start), ctx.reason))
            self.next_nudge = now + self.t.nudge_repeat_s

    def _tick_deferred(self, now, idle, ctx, acts, evs) -> None:
        if ctx.normal:
            if self.normal_since is None:
                self.normal_since = now
            if now - self.normal_since >= self.t.leave_deferred_after_s and idle < self.t.idle_hold_s:
                log.info("context back to normal, running the overdue break")
                self.phase = WORKING
                self.warned = False
                self.due_at = now
                self._due(now, idle, ctx, acts, evs)
                acts.append(Action("state"))
            return
        self.normal_since = None
        if ctx.reason and ctx.reason != self.defer_reason:
            self.defer_reason = ctx.reason
        self._maybe_nudge(now, ctx, acts, evs)

    def _begin_break(self, now, acts) -> None:
        self.phase = BREAK
        self.break_started = now
        acts.append(Action("break"))
        acts.append(Action("state"))

    def _reset(self, now: float) -> None:
        self.phase = WORKING
        self.sit_start = now
        self.due_at = now + self.t.work_s
        self.snoozes_used = 0
        self.warned = False
        self.next_nudge = None
        self.normal_since = None
        self.defer_reason = ""
        self.next_sit_at = self.t.sit_nudge_s
        self.next_posture = now + self.t.posture_s
        self._before_stand = None

    # ------------------------------------------------------ user commands
    def on_break_end(self, result: str, now: float) -> List[Event]:
        """result: completed | skipped | snoozed | standing | escaped | timeout | interrupted | error"""
        started = self.break_started if self.break_started is not None else now
        dur = max(0.0, now - started)
        sat = max(0.0, started - self.sit_start)
        self.break_started = None
        evs: List[Event] = []
        if result == "snoozed":
            self.snoozes_used += 1
            evs.append(Event("break_snoozed", dur, sat, f"{self.snoozes_used}/{self.t.max_snoozes}"))
            self.phase = WORKING
            self.due_at = now + self.t.snooze_s
            self.warned = False
        elif result == "standing":
            evs.append(self._enter_standing(now, sat, "break screen"))
        elif result == "interrupted" and dur < self.t.break_s * 0.5:
            evs.append(Event("break_interrupted", dur, sat, "call started during break"))
            self.phase = DEFERRED
            self.defer_reason = "call started during break"
            self.normal_since = None
            self.next_nudge = now + self.t.nudge_repeat_s
        else:
            kind = {
                "completed": "break_taken",
                "interrupted": "break_taken",
                "skipped": "break_skipped",
                "escaped": "break_skipped",
                "timeout": "break_skipped",
                "error": "break_error",
            }.get(result, "break_skipped")
            evs.append(Event(kind, dur, sat, result))
            self._reset(now)
        if self.pause_until is not None and now < self.pause_until:
            self.phase = PAUSED
        return evs

    def force_break(self, now: float) -> List[Action]:
        if self.phase == BREAK:
            return []
        acts: List[Action] = []
        self._leave_standing(now, "break now")
        if self.phase == WARNING:
            acts.append(Action("cancel_warn"))
        self.pause_until = None
        self.away = False
        self._begin_break(now, acts)
        return acts

    def pause(self, until: float, now: float) -> List[Action]:
        acts: List[Action] = []
        self._leave_standing(now, "paused")
        if self.phase == WARNING:
            acts.append(Action("cancel_warn"))
        self.pause_until = until
        if self.phase != BREAK:
            self.phase = PAUSED
        acts.append(Action("state"))
        return acts

    def resume(self, now: float) -> List[Action]:
        self.pause_until = None
        if self.phase == PAUSED:
            self._reset(now)
        return [Action("state")]

    def retry_ambient(self, kind: str, now: float, delay: float = 15.0) -> None:
        """The UI couldn't show a sit/posture nudge right now (something else was on screen): try again soon."""
        if kind == "posture":
            self.next_posture = now + delay
        elif kind in ("sit_nudge", "stand_nudge"):
            self.next_sit_at = (now - self._stretch_start()) + delay

    def update_timing(self, timing: Timing, now: float) -> None:
        self.t = timing
        spent = now - self._stretch_start()
        self.next_sit_at = timing.sit_nudge_s if spent < timing.sit_nudge_s else spent + timing.sit_repeat_s
        self.next_posture = min(self.next_posture, now + timing.posture_s)
        if self.phase in (WORKING, WARNING) and self.snoozes_used == 0 and not self.away:
            self.due_at = max(self.sit_start + timing.work_s, now + timing.warn_s + 5)
            if self.phase == WORKING:
                self.warned = False
