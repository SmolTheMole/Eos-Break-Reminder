"""Scheduler tests with simulated time. Run:  python -m unittest discover -s tests -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from eos.config import Config  # noqa: E402
from eos.core import (BREAK, DEFERRED, PAUSED, STANDING, WARNING, WORKING, Context, Scheduler,  # noqa: E402
                      Timing)

NORMAL = Context()
GAME = Context("game", "full screen game.exe")
CALL = Context("call", "microphone in use by Teams")
T0 = 1_000_000.0


class Sim:
    def __init__(self, **timing):
        self.s = Scheduler(Timing(**timing), T0)
        self.t = T0
        self.log = []  # (time, action kinds, event kinds)

    def run(self, seconds, idle=lambda t: 0.0, ctx=lambda t: NORMAL, locked=lambda t: False, step=1.0):
        end = self.t + seconds
        while self.t < end - 1e-9:
            self.t += step
            acts, evs = self.s.tick(self.t, idle(self.t), locked(self.t), ctx(self.t))
            if acts or evs:
                self.log.append((self.t - T0, [a.kind for a in acts], [e.kind for e in evs]))
        return self

    def first(self, kind):
        for t, acts, evs in self.log:
            if kind in acts or kind in evs:
                return t
        return None

    def count(self, kind):
        return sum(acts.count(kind) + evs.count(kind) for _, acts, evs in self.log)


class TestBasics(unittest.TestCase):
    def test_warning_then_break_on_time(self):
        sim = Sim().run(35 * 60 + 5)
        self.assertEqual(sim.first("warn"), 35 * 60 - 30)
        self.assertEqual(sim.first("break"), 35 * 60)
        self.assertEqual(sim.s.phase, BREAK)

    def test_no_warning_when_disabled(self):
        sim = Sim(warn_s=0).run(35 * 60 + 1)
        self.assertIsNone(sim.first("warn"))
        self.assertEqual(sim.first("break"), 35 * 60)

    def test_completed_break_restarts_timer(self):
        sim = Sim().run(35 * 60)
        evs = sim.s.on_break_end("completed", sim.t + 90)
        self.assertEqual(evs[0].kind, "break_taken")
        self.assertAlmostEqual(evs[0].sat_for_s, 35 * 60)
        sim.t += 90
        self.assertEqual(sim.s.phase, WORKING)
        self.assertAlmostEqual(sim.s.seconds_until_due(sim.t), 35 * 60)

    def test_skip_logged_and_restarts(self):
        sim = Sim().run(35 * 60)
        evs = sim.s.on_break_end("skipped", sim.t + 4)
        self.assertEqual(evs[0].kind, "break_skipped")
        self.assertEqual(sim.s.phase, WORKING)


class TestSnooze(unittest.TestCase):
    def test_snooze_limits(self):
        sim = Sim().run(35 * 60)
        self.assertEqual(sim.s.snoozes_left, 2)
        sim.s.on_break_end("snoozed", sim.t)
        self.assertEqual(sim.s.snoozes_left, 1)
        sim.log.clear()
        sim.run(5 * 60)
        self.assertEqual(sim.first("warn"), 35 * 60 + 5 * 60 - 30)
        self.assertEqual(sim.first("break"), 35 * 60 + 5 * 60)
        sim.s.on_break_end("snoozed", sim.t)
        self.assertEqual(sim.s.snoozes_left, 0)
        sim.run(5 * 60)
        sim.s.on_break_end("completed", sim.t)
        self.assertEqual(sim.s.snoozes_left, 2)  # reset after a real break


class TestIdle(unittest.TestCase):
    def test_idle_threshold_resets_and_no_nag_on_return(self):
        # away from minute 20 to minute 25 (5 min > 3 min threshold)
        idle = lambda t: (t - T0 - 1200) if 1200 <= t - T0 < 1500 else 0.0
        sim = Sim().run(1500 + 60, idle=idle)
        self.assertEqual(sim.count("idle_reset"), 1)
        # next break is a full 35 min after coming back
        self.assertAlmostEqual(sim.s.seconds_until_due(sim.t), 35 * 60 - 60, delta=2)

    def test_short_idle_does_not_reset(self):
        idle = lambda t: (t - T0 - 600) if 600 <= t - T0 < 700 else 0.0  # 100 s
        sim = Sim().run(800, idle=idle)
        self.assertEqual(sim.count("idle_reset"), 0)

    def test_away_near_due_counts_as_break(self):
        # leave 1 min before the break is due, stay away 2 min (break is 90 s)
        start = 34 * 60
        idle = lambda t: (t - T0 - start) if start <= t - T0 < start + 120 else 0.0
        sim = Sim().run(start + 130, idle=idle)
        self.assertIsNone(sim.first("break"))
        self.assertEqual(sim.count("idle_reset"), 1)

    def test_break_waits_while_you_are_away(self):
        start = 35 * 60 - 25
        idle = lambda t: (t - T0 - start) if start <= t - T0 < start + 40 else 0.0  # 40 s: too short to count
        sim = Sim().run(start + 39, idle=idle)
        self.assertIsNone(sim.first("break"))
        sim.run(3, idle=idle)  # you come back
        self.assertIsNotNone(sim.first("break"))

    def test_return_from_short_absence_postpones(self):
        start = 34 * 60 + 20  # away 70 s, back 10 s before due
        idle = lambda t: (t - T0 - start) if start <= t - T0 < start + 70 else 0.0
        sim = Sim(away_window_s=0).run(start + 72, idle=idle)
        self.assertGreaterEqual(sim.s.seconds_until_due(sim.t), 115)
        self.assertIsNotNone(sim.first("cancel_warn"))  # the warning shown before you left is withdrawn
        self.assertIsNone(sim.first("break"))

    def test_display_required_blocks_idle_credit(self):
        idle = lambda t: (t - T0 - 600) if t - T0 >= 600 else 0.0  # watching a video, no input
        video = Context(display_required=True)
        sim = Sim().run(35 * 60, idle=idle, ctx=lambda t: video)
        self.assertEqual(sim.count("idle_reset"), 0)

    def test_call_blocks_idle_credit(self):
        idle = lambda t: (t - T0 - 600) if t - T0 >= 600 else 0.0
        sim = Sim().run(20 * 60, idle=idle, ctx=lambda t: CALL)
        self.assertEqual(sim.count("idle_reset"), 0)

    def test_lock_counts_as_idle(self):
        locked = lambda t: 600 <= t - T0 < 900
        sim = Sim().run(1000, locked=locked)
        self.assertEqual(sim.count("idle_reset"), 1)

    def test_sleep_gap_resets(self):
        sim = Sim().run(600)
        sim.run(1, step=1)
        sim.t += 3600  # PC asleep for an hour
        acts, evs = sim.s.tick(sim.t, 2.0, False, NORMAL)
        self.assertEqual([e.kind for e in evs], ["idle_reset"])
        self.assertIn("sleep", evs[0].detail)


class TestGamesAndCalls(unittest.TestCase):
    def test_game_gets_soft_nudges_never_break(self):
        sim = Sim(nudge_repeat_s=600).run(60 * 60, ctx=lambda t: GAME)
        self.assertIsNone(sim.first("break"))
        self.assertIsNone(sim.first("warn"))
        self.assertEqual(sim.first("nudge"), 35 * 60)
        self.assertEqual(sim.count("nudge"), 3)  # 35, 45, 55 min
        self.assertEqual(sim.s.phase, DEFERRED)

    def test_game_mode_off_is_silent(self):
        sim = Sim(game_mode="off").run(60 * 60, ctx=lambda t: GAME)
        self.assertEqual(sim.count("nudge"), 0)
        self.assertEqual(sim.s.phase, DEFERRED)

    def test_break_follows_when_game_ends(self):
        ctx = lambda t: GAME if t - T0 < 40 * 60 else NORMAL
        sim = Sim().run(42 * 60, ctx=ctx)
        warn_at = sim.first("warn")
        self.assertIsNotNone(warn_at)
        self.assertGreaterEqual(warn_at, 40 * 60 + 10)  # waits 10 s of normal use first
        self.assertEqual(sim.first("break"), warn_at + 30)

    def test_call_during_warning_cancels_it(self):
        ctx = lambda t: CALL if t - T0 >= 35 * 60 - 10 else NORMAL
        sim = Sim().run(35 * 60 + 5, ctx=ctx)
        self.assertIsNotNone(sim.first("warn"))
        self.assertIsNotNone(sim.first("cancel_warn"))
        self.assertIsNone(sim.first("break"))
        self.assertEqual(sim.first("nudge"), 35 * 60)

    def test_call_pause_mode(self):
        sim = Sim(call_mode="pause").run(40 * 60, ctx=lambda t: CALL)
        self.assertEqual(sim.count("nudge"), 0)
        self.assertEqual(sim.s.phase, DEFERRED)

    def test_short_interrupted_break_is_deferred(self):
        sim = Sim().run(35 * 60)
        sim.s.on_break_end("interrupted", sim.t + 20)
        self.assertEqual(sim.s.phase, DEFERRED)

    def test_game_idle_needs_full_threshold(self):
        # gamepad play: no keyboard/mouse input for 2 min while break is pending
        idle = lambda t: (t - T0 - 35 * 60) if t - T0 >= 35 * 60 else 0.0
        sim = Sim().run(35 * 60 + 120, ctx=lambda t: GAME, idle=idle)
        self.assertEqual(sim.count("idle_reset"), 0)


class TestAmbientNudges(unittest.TestCase):
    def times(self, sim, kind):
        return [t for t, acts, _ in sim.log if kind in acts]

    def test_sit_nudge_after_20_then_every_10(self):
        sim = Sim(work_s=60 * 60).run(45 * 60)
        self.assertEqual(self.times(sim, "sit_nudge"), [20 * 60, 30 * 60, 40 * 60])

    def test_posture_every_15_and_never_with_sit_nudge(self):
        sim = Sim(work_s=60 * 60).run(46 * 60)
        # 30:00 collides with a sitting nudge, so the arrow waits 20 s
        self.assertEqual(self.times(sim, "posture"), [15 * 60, 30 * 60 + 20, 45 * 60 + 20])

    def test_quiet_near_the_break(self):
        sim = Sim(work_s=20 * 60 + 30).run(20 * 60 + 30)  # break due 30 s after the 20-min mark
        self.assertEqual(self.times(sim, "sit_nudge"), [])

    def test_not_while_gaming_or_away(self):
        sim = Sim(work_s=60 * 60).run(25 * 60, ctx=lambda t: GAME)
        self.assertEqual(self.times(sim, "sit_nudge") + self.times(sim, "posture"), [])
        idle = lambda t: (t - T0 - 1170) if t - T0 >= 1170 else 0.0
        sim = Sim(work_s=60 * 60, idle_threshold_s=999).run(21 * 60, idle=idle)
        self.assertEqual(self.times(sim, "sit_nudge"), [])

    def test_reset_by_a_break(self):
        sim = Sim().run(35 * 60)
        self.assertEqual(self.times(sim, "sit_nudge"), [20 * 60, 30 * 60])
        sim.s.on_break_end("completed", sim.t)
        sim.log.clear()
        start = sim.t - T0
        sim.run(21 * 60)
        self.assertEqual(self.times(sim, "sit_nudge"), [start + 20 * 60])
        self.assertEqual(self.times(sim, "posture"), [start + 15 * 60])

    def test_retry_when_screen_busy(self):
        sim = Sim(work_s=60 * 60).run(15 * 60)
        self.assertEqual(self.times(sim, "posture"), [15 * 60])
        sim.s.retry_ambient("posture", sim.t)  # the UI was busy
        sim.run(20)
        self.assertEqual(self.times(sim, "posture"), [15 * 60, 15 * 60 + 15])

    def test_disabled(self):
        sim = Sim(work_s=60 * 60, sit_nudge_s=0, posture_s=0).run(50 * 60)
        self.assertEqual(self.times(sim, "sit_nudge") + self.times(sim, "posture"), [])


class TestPause(unittest.TestCase):
    def test_pause_and_auto_resume(self):
        sim = Sim().run(10 * 60)
        sim.s.pause(sim.t + 30 * 60, sim.t)
        sim.run(31 * 60)
        self.assertIsNone(sim.first("break"))
        self.assertEqual(sim.s.phase, WORKING)
        self.assertAlmostEqual(sim.s.seconds_until_due(sim.t), 35 * 60 - 60, delta=2)

    def test_pause_cancels_warning(self):
        sim = Sim().run(35 * 60 - 20)
        self.assertEqual(sim.s.phase, WARNING)
        acts = sim.s.pause(sim.t + 600, sim.t)
        self.assertIn("cancel_warn", [a.kind for a in acts])
        self.assertEqual(sim.s.phase, PAUSED)

    def test_break_now_clears_pause(self):
        sim = Sim().run(60)
        sim.s.pause(sim.t + 3600, sim.t)
        acts = sim.s.force_break(sim.t)
        self.assertIn("break", [a.kind for a in acts])
        self.assertIsNone(sim.s.pause_until)


class TestStanding(unittest.TestCase):
    MIN = 60

    def stand(self, sim):
        acts, evs = sim.s.start_standing(sim.t, "test")
        sim.log.append((sim.t - T0, [a.kind for a in acts], [e.kind for e in evs]))
        return acts, evs

    def test_ends_itself_with_a_nudge_then_sitting_timer_runs(self):
        sim = Sim().run(20 * self.MIN)
        _, evs = self.stand(sim)
        self.assertEqual((evs[0].kind, evs[0].sat_for_s), ("stand_start", 20 * 60))
        sim.run(45 * self.MIN + 1)
        self.assertEqual(sim.first("stand_over"), (20 + 45) * 60)
        self.assertEqual(sim.count("stand_end"), 1)
        self.assertEqual(sim.s.phase, WORKING)
        self.assertIsNone(sim.first("break"))
        sim.run(35 * self.MIN)
        self.assertEqual(sim.first("break"), (20 + 45 + 35) * 60)

    def test_posture_and_time_notes_continue(self):
        sim = Sim()
        self.stand(sim)
        sim.run(45 * self.MIN)
        self.assertEqual([t for t, a, _ in sim.log if "posture" in a], [15 * 60, 30 * 60 + 20])
        self.assertEqual([t for t, a, _ in sim.log if "stand_nudge" in a], [20 * 60, 30 * 60, 40 * 60])
        self.assertIsNone(sim.first("sit_nudge"))

    def test_standing_is_not_sitting(self):
        sim = Sim().run(10 * self.MIN)
        self.stand(sim)
        sim.run(10 * self.MIN)
        self.assertEqual(sim.s.sit_seconds(sim.t), 0)
        self.assertEqual(sim.s.status(sim.t), "Standing, 35 min left")

    def test_sitting_down_starts_a_full_timer(self):
        sim = Sim().run(30 * self.MIN)
        self.stand(sim)
        sim.run(10 * self.MIN)
        _, evs = sim.s.stop_standing(sim.t, "hotkey")
        self.assertEqual((evs[0].kind, evs[0].duration_s), ("stand_end", 600))
        self.assertAlmostEqual(sim.s.seconds_until_due(sim.t), 35 * 60)

    def test_mispress_does_not_wipe_sitting_time(self):
        sim = Sim().run(30 * self.MIN)
        self.stand(sim)
        sim.run(5)
        _, evs = sim.s.stop_standing(sim.t)
        self.assertEqual(evs[0].kind, "stand_cancelled")
        sim.run(5 * self.MIN)
        self.assertEqual(sim.first("break"), 35 * 60)

    def test_during_warning_and_overdue(self):
        sim = Sim().run(35 * self.MIN - 10)
        self.assertEqual(sim.s.phase, WARNING)
        acts, _ = self.stand(sim)
        self.assertIn("cancel_warn", [a.kind for a in acts])
        sim.run(5 * self.MIN)
        self.assertEqual(sim.s.phase, STANDING)
        sim = Sim().run(40 * self.MIN, ctx=lambda t: GAME)
        self.assertEqual(sim.s.phase, DEFERRED)
        self.stand(sim)
        sim.run(5)
        sim.s.stop_standing(sim.t)      # mis-press while overdue: still overdue
        sim.run(5, ctx=lambda t: GAME)
        self.assertEqual(sim.s.phase, DEFERRED)

    def test_natural_break_and_lock_end_it(self):
        for kw in ({"idle": lambda t: t - T0 - 600}, {"locked": lambda t: True}):
            sim = Sim()
            self.stand(sim)
            sim.run(10 * self.MIN).run(4 * self.MIN, **kw)
            self.assertEqual((sim.count("stand_end"), sim.count("idle_reset")), (1, 1))
            self.assertIsNone(sim.first("stand_over"))
            self.assertEqual(sim.s.phase, WORKING)

    def test_time_up_waits_until_you_look(self):
        sim = Sim()
        self.stand(sim)
        sim.run(44 * self.MIN)
        start = sim.t
        sim.run(100, idle=lambda t: t - start)
        self.assertIsNone(sim.first("stand_over"))
        sim.run(2)
        self.assertEqual(sim.count("stand_over"), 1)

    def test_games_and_calls_follow_their_modes(self):
        for ctx, timing, expected in ((GAME, {}, 1), (GAME, {"game_mode": "off"}, 0),
                                      (CALL, {}, 1), (CALL, {"call_mode": "pause"}, 0)):
            sim = Sim(**timing)
            self.stand(sim)
            sim.run(46 * self.MIN, ctx=lambda t: ctx)
            self.assertEqual(sim.count("stand_over"), expected)
            self.assertEqual(sim.count("posture") + sim.count("stand_nudge"), 0)
            self.assertEqual(sim.s.phase, WORKING)

    def test_with_pause_and_break(self):
        sim = Sim()
        self.stand(sim)
        sim.run(5 * self.MIN)
        sim.s.pause(sim.t + 3600, sim.t)
        sim.run(2)
        self.assertEqual((sim.s.phase, sim.count("stand_end")), (PAUSED, 1))
        self.stand(sim)                 # pressing the hotkey while paused ends the pause
        self.assertEqual(sim.s.phase, STANDING)
        self.assertIsNone(sim.s.pause_until)
        sim.s.force_break(sim.t)
        self.assertEqual(sim.s.phase, BREAK)
        self.assertEqual(sim.s.start_standing(sim.t), ([], []))
        self.assertEqual(sim.s.on_break_end("completed", sim.t + 90)[0].sat_for_s, 0)

    def test_button_on_the_break_screen(self):
        sim = Sim().run(35 * self.MIN)
        self.assertEqual(sim.s.phase, BREAK)
        evs = sim.s.on_break_end("standing", sim.t + 3)
        self.assertEqual([(e.kind, e.sat_for_s) for e in evs], [("stand_start", 35 * 60)])
        self.assertEqual(sim.s.phase, STANDING)
        sim.log.clear()
        sim.run(44 * self.MIN)
        self.assertIsNone(sim.first("break"))
        sim.run(65)
        self.assertEqual(sim.count("stand_over"), 1)

    def test_button_then_mispress_brings_the_break_back(self):
        sim = Sim().run(35 * self.MIN)
        sim.s.on_break_end("standing", sim.t)
        sim.run(10)
        sim.s.stop_standing(sim.t)
        sim.log.clear()
        sim.run(35)
        self.assertEqual((sim.count("warn"), sim.count("break")), (1, 1))

    def test_new_length_applies_right_away(self):
        sim = Sim()
        self.stand(sim)
        sim.run(10 * self.MIN)
        sim.s.update_timing(Timing(stand_s=20 * 60), sim.t)
        self.assertAlmostEqual(sim.s.seconds_until_due(sim.t), 10 * 60)

    def test_stats_count_standing_apart(self):
        import tempfile
        from pathlib import Path
        from eos.core import Event
        from eos.stats import Stats
        with tempfile.TemporaryDirectory() as d:
            st = Stats(Path(d) / "breaks.csv", True)
            for ev in (Event("stand_start", 0, 1200), Event("stand_end", 1800), Event("stand_cancelled", 50)):
                st.record(ev)
            self.assertEqual(st.summary()[1], "Longest sit today: 20 min, standing: 30 min")
            self.assertEqual(Stats(st.path, True).summary(), st.summary())


class TestHotkey(unittest.TestCase):
    def test_parse(self):
        from eos import hotkey
        self.assertEqual(hotkey.normalise(" control + ALT+s "), "Ctrl+Alt+S")
        self.assertEqual(hotkey.normalise(""), "")
        self.assertEqual(hotkey.codes("Ctrl+Alt+S"), (0x0003, 0x53))
        self.assertEqual(hotkey.codes("Win+Shift+F9"), (0x000C, 0x78))
        for bad in ("S", "Shift+S", "Ctrl+Alt", "Ctrl+Alt+S+D", "Ctrl+Alt+Foo", "Ctrl++S"):
            with self.assertRaises(ValueError, msg=bad):
                hotkey.normalise(bad)

    def test_bad_setting_falls_back(self):
        self.assertEqual(Config.from_dict({"stand_hotkey": "banana"}).stand_hotkey, "Ctrl+Alt+S")
        self.assertEqual(Config.from_dict({"stand_hotkey": ""}).stand_hotkey, "")
        self.assertEqual(Config().stand_minutes, 45)


class TestEscTaps(unittest.TestCase):
    def presses(self, times, hold=0.05, until=None):
        """Poll every 15 ms while the key goes down at the given times; returns when it triggered."""
        from eos.overlay import TapCounter
        tc = TapCounter()
        for i in range(int((until or times[-1] + 1) / 0.015)):
            t = i * 0.015
            if tc.feed(any(p <= t < p + hold for p in times), t):
                return t
        return None

    def test_three_quick_presses(self):
        self.assertAlmostEqual(self.presses([0.1, 0.3, 0.5]), 0.5, delta=0.02)
        self.assertIsNotNone(self.presses([0.1, 0.22, 0.34]))

    def test_not_two_slow_or_held(self):
        self.assertIsNone(self.presses([0.1, 0.3]))
        self.assertIsNone(self.presses([0.1, 0.9, 1.7]))
        self.assertIsNone(self.presses([0.1], hold=8, until=9))

    def test_same_press_reported_twice_counts_once(self):
        from eos.overlay import TapCounter
        tc = TapCounter()
        for t in (0.0, 0.2):
            for dt, down in ((0, True), (0.02, False), (0.03, True), (0.04, False)):
                self.assertFalse(tc.feed(down, t + dt))
        self.assertEqual(tc.count, 2)

    def test_held_from_before_the_break_is_not_a_press(self):
        from eos.overlay import TapCounter
        tc = TapCounter(down=True)
        tc.feed(True, 1.0)
        self.assertEqual(tc.count, 0)


class TestWatchdogEsc(unittest.TestCase):
    def check(self, silent_s):
        from unittest import mock
        from eos.watchdog import Watchdog
        wd = Watchdog(None)
        wd._die = mock.Mock()
        wd.overlay_open(2000)
        with mock.patch("eos.watchdog.winapi.key_down", return_value=True):
            for t in range(1000, 1010):
                wd.beat(t - silent_s)
                wd._check(t)
        return wd._die.called

    def test_holding_esc_only_restarts_a_frozen_app(self):
        self.assertFalse(self.check(silent_s=1))
        self.assertTrue(self.check(silent_s=10))


class TestNewApps(unittest.TestCase):
    LOL = ("LeagueClientUx.exe", "C:\\Riot Games\\League of Legends\\LeagueClientUx.exe")

    def front(self, w, app, start=0, seconds=12, skip=(), ok=True):
        return [t for t in range(start, start + seconds, 2) if w.feed(t, app[0], app[1], skip, ok)]

    def test_asks_once_after_a_few_seconds(self):
        from eos.newapps import AppWatch
        w = AppWatch()
        self.assertEqual(self.front(w, self.LOL, seconds=300), [8])
        w = AppWatch()
        self.front(w, self.LOL, seconds=6)
        self.front(w, ("chrome.exe", "C:\\x\\chrome.exe"), start=6)
        self.assertEqual(self.front(w, self.LOL, start=20, seconds=6), [])

    def test_leaves_known_apps_alone(self):
        from eos.newapps import AppWatch
        for app, skip in ((("chrome.exe", "C:\\x\\chrome.exe"), ()), (("", ""), ()),
                          (("Taskmgr.exe", "C:\\Windows\\System32\\Taskmgr.exe"), ()),
                          (self.LOL, ["leagueclientux.exe"]), (self.LOL, ["LeagueClientUx"])):
            self.assertEqual(self.front(AppWatch(), app, skip=skip), [], app)
        self.assertEqual(self.front(AppWatch(), self.LOL, ok=False), [])

    def test_answers_are_remembered(self):
        from eos.newapps import AppWatch
        w = AppWatch()
        w.answered(self.LOL[0], False)
        w = AppWatch(w.to_dict())
        self.assertEqual(self.front(w, self.LOL), [])
        w.forget()
        self.assertEqual(self.front(w, self.LOL, start=20), [20])  # in front long enough already

    def test_no_answer_three_times_means_no(self):
        from eos.newapps import AppWatch
        saved = None
        for expected in ([8], [8], [8], []):
            w = AppWatch(saved)            # each run of Eos may ask once
            self.assertEqual(self.front(w, self.LOL), expected)
            if expected:
                w.answered(self.LOL[0], None)
            saved = w.to_dict()

    def test_not_two_questions_in_a_row_and_bad_state(self):
        from eos.newapps import AppWatch
        w = AppWatch({"not_games": 5, "asked": ["x"]})
        self.assertEqual(self.front(w, self.LOL), [8])
        self.assertEqual(self.front(w, ("other.exe", "D:\\other.exe"), start=20, seconds=80), [68])


class TestUpdates(unittest.TestCase):
    DATA = b"pretend installer" * 1000

    def release(self, tag="v1.4", **asset):
        import hashlib
        from eos import updates
        a = {"name": updates.SETUP, "state": "uploaded", "size": len(self.DATA),
             "browser_download_url": updates.FILE_URL + f"{tag}/{updates.SETUP}",
             "digest": "sha256:" + hashlib.sha256(self.DATA).hexdigest(), **asset}
        return {"tag_name": tag, "draft": False, "prerelease": False, "assets": [{"name": "x.zip"}, a]}

    def test_versions(self):
        from eos.updates import newer, parse_version
        self.assertEqual(parse_version("v1.3"), parse_version("1.3.0"))
        self.assertEqual(parse_version("v.1.0"), (1,))
        self.assertEqual(parse_version("nightly"), ())
        self.assertTrue(newer("v1.10", "1.9.2"))
        for same_or_older in ("1.3", "v1.3.0", "1.2.9", "latest", ""):
            self.assertFalse(newer(same_or_older, "1.3.0"), same_or_older)

    def test_read_release(self):
        from eos.updates import read_release
        self.assertEqual(read_release(self.release()).version, "1.4")
        self.assertIsNone(read_release({**self.release(), "prerelease": True}))
        self.assertIsNone(read_release({**self.release(), "assets": []}))       # exe not attached yet
        self.assertIsNone(read_release({"message": "Not Found"}))
        for bad in ({"digest": None}, {"digest": "sha256:12"}, {"browser_download_url": "https://evil.example/Eos-Setup.exe"},
                    {"state": "starter"}, {"size": 0}, {"size": 10**10}):
            self.assertIsNone(read_release(self.release(**bad)), bad)

    def download(self, served):
        import io
        import tempfile
        from pathlib import Path
        from unittest import mock
        from eos import updates
        rel = updates.read_release(self.release())
        with tempfile.TemporaryDirectory() as d, mock.patch.object(updates, "_open", return_value=io.BytesIO(served)):
            try:
                return updates.download(rel, Path(d)).read_bytes()
            finally:
                self.left_over = [p.name for p in Path(d).iterdir()]

    def test_download_is_verified(self):
        from eos.updates import UpdateError
        self.assertEqual(self.download(self.DATA), self.DATA)
        for bad in (self.DATA[:-1], self.DATA + b"x", self.DATA[:-1] + b"X", b""):
            with self.assertRaises(UpdateError):
                self.download(bad)
            self.assertEqual(self.left_over, [])

    def test_only_https(self):
        from unittest import mock
        from eos import updates
        reply = mock.Mock(**{"geturl.return_value": "http://example.com/x"})
        with mock.patch("urllib.request.urlopen", return_value=reply), self.assertRaises(updates.UpdateError):
            updates._open("https://github.com/x", 1)

    def test_updater_reports_back(self):
        import queue
        from unittest import mock
        from eos import updates
        q, seen = queue.Queue(), []
        for current, reply, expected in (("1.3.0", self.release(), ("1.4", "")), ("1.4.0", self.release(), (None, "")),
                                         ("1.3.0", OSError("offline"), (None, "Couldn't reach GitHub."))):
            up = updates.Updater(lambda fn, *a: q.put(fn), current)
            side = {"side_effect": reply} if isinstance(reply, Exception) else {
                "return_value": updates.read_release(reply)}
            with mock.patch.object(updates, "latest", **side):
                self.assertTrue(up.check(lambda rel, err: seen.append((rel and rel.version, err))))
                self.assertFalse(up.check(None))            # one at a time
                q.get(timeout=5)()
            self.assertEqual(seen.pop(), expected)
            self.assertFalse(up.busy)

    def test_clean_up(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from eos import updates
        with tempfile.TemporaryDirectory() as d, mock.patch("tempfile.gettempdir", return_value=d):
            for name in ("Eos-update-abc", "something-else"):
                (Path(d) / name).mkdir()
                (Path(d) / name / "file").write_text("x")
            updates.clean_up()
            self.assertEqual([p.name for p in Path(d).iterdir()], ["something-else"])

    def test_setup_environment(self):
        from eos.updates import clean_env, setup_command
        env = clean_env({"PATH": "x", "_PYI_ARCHIVE_FILE": "a", "_MEIPASS2": "b"})
        self.assertEqual(env, {"PATH": "x", "PYINSTALLER_RESET_ENVIRONMENT": "1"})
        self.assertIn("/RELAUNCH=C:\\a b\\Eos.exe", setup_command("s.exe", "C:\\a b\\Eos.exe"))


class TestConfig(unittest.TestCase):
    def test_bad_values_fall_back(self):
        cfg = Config.from_dict({"work_minutes": "abc", "break_seconds": 99999, "game_mode": "nope",
                                "prompts": "a\nb\n\n", "chime_enabled": "false", "unknown": 1})
        self.assertEqual(cfg.work_minutes, 35.0)
        self.assertEqual(cfg.break_seconds, 1800)
        self.assertEqual(cfg.game_mode, "soft")
        self.assertEqual(cfg.prompts, ["a", "b"])
        self.assertFalse(cfg.chime_enabled)

    def test_old_test_folder_gets_fast_values_for_new_settings(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "settings.json"
            p.write_text(json.dumps({"work_minutes": 3.0}))
            cfg = Config.load(p, test=True)
            self.assertEqual((cfg.work_minutes, cfg.stand_minutes), (3.0, 2.0))
            self.assertEqual(Config.load(p).stand_minutes, 45)

    def test_timing_from_config(self):
        t = Timing.from_config(Config(warning_enabled=False))
        self.assertEqual(t.warn_s, 0)
        self.assertEqual(t.work_s, 35 * 60)




class TestMigration(unittest.TestCase):
    def test_copies_old_settings_once(self):
        import tempfile
        from pathlib import Path
        from eos.migrate import migrate_data
        with tempfile.TemporaryDirectory() as d:
            old, new = Path(d) / "Upright", Path(d) / "Eos"
            (old / "sounds").mkdir(parents=True)
            (new / "sounds").mkdir(parents=True)
            (old / "settings.json").write_text('{"work_minutes": 40}')
            (old / "sounds" / "chime.wav").write_bytes(b"x")
            self.assertTrue(migrate_data(new, old))
            self.assertEqual((new / "settings.json").read_text(), '{"work_minutes": 40}')
            self.assertTrue((new / "sounds" / "chime.wav").exists())
            (new / "settings.json").write_text('{"work_minutes": 30}')   # new settings win next time
            self.assertFalse(migrate_data(new, old))
            self.assertEqual((new / "settings.json").read_text(), '{"work_minutes": 30}')

    def test_nothing_to_migrate(self):
        import tempfile
        from pathlib import Path
        from eos.migrate import migrate_data
        with tempfile.TemporaryDirectory() as d:
            new = Path(d) / "Eos"
            new.mkdir()
            self.assertFalse(migrate_data(new, Path(d) / "Upright"))




class TestShortcut(unittest.TestCase):
    def test_script_has_target_icon_and_places(self):
        from eos import shortcut
        ps = shortcut.build_script(["start", "desktop"])
        self.assertIn("run_eos.pyw", ps)
        self.assertIn("eos.ico", ps)
        self.assertIn("GetFolderPath('Programs')", ps)
        self.assertIn("GetFolderPath('Desktop')", ps)
        self.assertNotIn("GetFolderPath('Desktop')", shortcut.build_script(["start"]))

    def test_quotes_are_escaped(self):
        from eos import shortcut
        self.assertEqual(shortcut._q("C:\\Users\\O'Neil"), "'C:\\Users\\O''Neil'")


if __name__ == "__main__":
    unittest.main()
