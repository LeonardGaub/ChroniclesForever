"""Race mode (docs/Race_Mode.md): two characters over the same level range on one played-time clock.

- A runner is one character's run of the range: from its level-up to the start level to its level-up to the end
  level. Its played time is the route's timeline over that span with breaks left out (as the replay skips them:
  cinematic.GAP_SKIP), so the race clock r (played seconds since the start) maps to each runner's own moment.
- Only ranges both characters fully cover can be raced: both have the level-up to the start and to the end level
  recorded (level 1 counts as reached where a route begins at level 1, a new character).
- The race ends when the first runner reaches the end level; the other's standing then is its level and how far
  into it (by the played time its level took).
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass, field
from typing import Iterable

from ..storage.repository import EventRow
from .cinematic import GAP_SKIP, Levels
from .route import Route, Timeline

LAST_LEVELS = 5            # the preset "last levels": this many levels up to the highest one both reached


def dings(events: Iterable[EventRow], route: Route) -> dict[int, int]:
    """When each level was reached (the first level-up to it) while the route was recorded."""
    events = [e for e in events if e.event_type == "level_up"]
    found: dict[int, int] = {}
    if not route.points:
        return found
    for e in events:
        level = e.payload.get("level")
        if isinstance(level, int) and route.start <= e.occurred_at <= route.end:
            if level not in found or e.occurred_at < found[level]:
                found[level] = e.occurred_at
    if Levels(events).at(route.start) == 1 and 1 not in found:
        found[1] = route.start               # a new character: level 1 from its first step
    return found


def common_levels(a: dict[int, int], b: dict[int, int]) -> list[int]:
    """The levels both runners reached on record, in order."""
    return sorted(set(a) & set(b))


def ranges_to(levels: list[int], start: int) -> list[int]:
    """The end levels a race from start can have."""
    return [lv for lv in levels if lv > start]


def presets(levels: list[int]) -> list[tuple[str, int, int]]:
    """(key, from, to) of the offered presets: the whole overlap, the last LAST_LEVELS levels."""
    if len(levels) < 2:
        return []
    found = [("whole", levels[0], levels[-1])]
    below = [lv for lv in levels if lv <= levels[-1] - LAST_LEVELS]
    last_from = below[-1] if below else levels[0]
    if last_from != levels[0]:
        found.append(("last", last_from, levels[-1]))
    return found


@dataclass
class Runner:
    """One character's run of the range."""
    character_id: str
    name: str
    class_file: str | None
    route: Route
    dings: dict[int, int]
    start: int                 # the level-up to the start level ...
    end: int                   # ... and to the end level
    timeline: Timeline = field(init=False)

    def __post_init__(self) -> None:
        self.timeline = self.route.timeline(self.start, self.end, GAP_SKIP)

    @property
    def total(self) -> float:
        """Played time of the whole range."""
        return self.played_at(self.end)

    def played_at(self, t: float) -> float:
        return self.timeline.to_value(t)

    def time_at(self, r: float) -> float:
        """The runner's moment at race time r (its end after it finished)."""
        if r >= self.total:
            return float(self.end)
        return self.timeline.to_time(max(0.0, r))

    def played_to(self, level: int) -> float | None:
        t = self.dings.get(level)
        return None if t is None else self.played_at(t)

    def standing(self, r: float, levels: Iterable[int]) -> tuple[int, float]:
        """(level, share of the way to the next one) at race time r, from the recorded level-ups."""
        reached = sorted(lv for lv in levels if lv in self.dings)
        times = [self.played_to(lv) for lv in reached]
        i = bisect.bisect_right(times, r) - 1
        if i < 0:
            return reached[0] if reached else 0, 0.0
        if i + 1 >= len(reached):
            return reached[i], 0.0
        span = times[i + 1] - times[i]
        return reached[i], min(0.999, (r - times[i]) / span) if span > 0 else 0.0


@dataclass
class Race:
    runners: tuple[Runner, Runner]     # mine first (left), the friend's second
    level_from: int
    level_to: int

    @property
    def length(self) -> float:
        """Race time until the first runner finishes."""
        return min(r.total for r in self.runners)

    def winner(self) -> int | None:
        """Index of the faster runner (None: a tie to the second)."""
        a, b = (round(r.total) for r in self.runners)
        return None if a == b else (0 if a < b else 1)

    def splits(self) -> list[tuple[int, float | None, float | None]]:
        """(level, played time to it for each runner) for every level of the range after the first."""
        rows = []
        for level in range(self.level_from + 1, self.level_to + 1):
            values = [r.played_to(level) for r in self.runners]
            if any(v is not None for v in values):
                rows.append((level, *values))
        return rows

    def levels(self) -> list[int]:
        return list(range(self.level_from, self.level_to + 1))


def make_runner(character_id: str, name: str, class_file: str | None, route: Route, events: Iterable[EventRow],
                level_from: int, level_to: int) -> Runner | None:
    found = dings(events, route)
    if level_from not in found or level_to not in found or found[level_to] <= found[level_from]:
        return None
    return Runner(character_id, name, class_file, route, found, found[level_from], found[level_to])
