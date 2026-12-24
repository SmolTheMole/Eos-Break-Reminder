"""Daily summary (always, in memory) and optional CSV log of every break event."""
from __future__ import annotations

import csv
import logging
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from .core import Event

log = logging.getLogger(__name__)

FIELDS = ["timestamp", "event", "duration_s", "sat_for_s", "detail"]
# Events after which you are no longer sitting: they close a "sit".
SIT_ENDING = {"break_taken", "break_skipped", "break_error", "idle_reset", "stand_start"}


class Stats:
    def __init__(self, csv_path: Path, enabled: bool):
        self.path = csv_path
        self.enabled = enabled
        self.day = date.today()
        self.counts: Counter = Counter()
        self.longest_sit = 0.0
        self.stood = 0.0  # seconds spent in standing mode today
        self._load_today()

    def _load_today(self) -> None:
        if not self.path.exists():
            return
        today = self.day.isoformat()
        try:
            with self.path.open(newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    if not row.get("timestamp", "").startswith(today):
                        continue
                    kind = row.get("event", "")
                    self.counts[kind] += 1
                    if kind in SIT_ENDING:
                        self.longest_sit = max(self.longest_sit, float(row.get("sat_for_s") or 0))
                    if kind == "stand_end":
                        self.stood += float(row.get("duration_s") or 0)
        except (OSError, ValueError, csv.Error):
            log.exception("could not read today's stats from %s", self.path)

    def _rollover(self) -> None:
        if date.today() != self.day:
            self.day = date.today()
            self.counts.clear()
            self.longest_sit = 0.0
            self.stood = 0.0

    def record(self, ev: Event) -> None:
        self._rollover()
        self.counts[ev.kind] += 1
        if ev.kind in SIT_ENDING:
            self.longest_sit = max(self.longest_sit, ev.sat_for_s)
        if ev.kind == "stand_end":
            self.stood += ev.duration_s
        if not self.enabled:
            return
        try:
            new = not self.path.exists()
            with self.path.open("a", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                if new:
                    w.writerow(FIELDS)
                w.writerow([
                    datetime.now().isoformat(timespec="seconds"),
                    ev.kind, round(ev.duration_s), round(ev.sat_for_s), ev.detail,
                ])
        except OSError:
            log.exception("could not write %s (is it open in Excel?)", self.path)

    def summary(self, current_sit_s: float = 0.0, current_stand_s: float = 0.0) -> tuple[str, str]:
        self._rollover()
        guided = self.counts["break_taken"]
        natural = self.counts["idle_reset"]
        skipped = self.counts["break_skipped"]
        longest = max(self.longest_sit, current_sit_s)
        line1 = f"Today: {guided + natural} breaks ({guided} guided, {natural} natural)"
        if skipped:
            line1 += f", {skipped} skipped"
        line2 = f"Longest sit today: {int(longest // 60)} min"
        stood = self.stood + current_stand_s
        if stood >= 60:
            line2 += f", standing: {int(stood // 60)} min"
        return line1, line2
