"""Race mode: shared levels, the played-time clock, the result's numbers, and a headless race of two halves."""

import os

import pytest
from conftest import event as E

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from forever_chronicle.domain import race as R  # noqa: E402
from forever_chronicle.domain.route import Route  # noqa: E402
from forever_chronicle.storage.repository import PositionPoint  # noqa: E402


def P(t, x=0.5, y=0.5, map_id=1413):
    return PositionPoint(t, None, map_id, x, y, None, False)


def walk(start, end, step=10):
    return [P(t, 0.3 + (t - start) * 1e-5) for t in range(start, end + 1, step)]


def test_dings_and_shared_levels():
    route = Route(walk(0, 1000))
    events = [E(100, "level_up", level=2), E(300, "level_up", level=3), E(5000, "level_up", level=4),
              E(400, "level_up", level=3)]
    assert R.dings(events, route) == {1: 0, 2: 100, 3: 300}, \
        "level 1 from the first step, the first level-up to a level, none outside the route"
    late = Route(walk(200, 1000))
    assert R.dings(events, late) == {3: 300}, "no level 1 or 2 for a character tracked from level 2"
    assert R.common_levels({1: 0, 2: 5, 3: 9}, {2: 1, 3: 2, 4: 3}) == [2, 3]
    levels = list(range(10, 31))
    assert R.presets(levels) == [("whole", 10, 30), ("last", 25, 30)]
    assert R.presets([10, 12]) == [("whole", 10, 12)], "no second preset when it is the whole overlap"
    assert R.presets([10]) == []
    assert R.ranges_to([10, 11, 12], 11) == [12]


def test_runner_clock_and_race():
    # Mine: level 2 at 100, 3 at 300, 4 at 700; a break of an hour between 400 and 4000 leaves no playing time.
    mine = Route(walk(0, 400) + walk(4000, 4400))
    mine_events = [E(100, "level_up", level=2), E(300, "level_up", level=3), E(4100, "level_up", level=4)]
    theirs = Route(walk(0, 1000))
    their_events = [E(150, "level_up", level=2), E(250, "level_up", level=3), E(800, "level_up", level=4)]
    a = R.make_runner("a", "Leon", "MAGE", mine, mine_events, 2, 4)
    b = R.make_runner("b", "Gigel", "ROGUE", theirs, their_events, 2, 4)
    assert R.make_runner("a", "Leon", None, mine, mine_events, 2, 5) is None, "the end level must be recorded"
    assert a.total == pytest.approx(400), "300 s to the break, 100 s after it"
    assert a.time_at(250) == pytest.approx(350)
    assert a.time_at(350) == pytest.approx(4050), "race time crosses the break"
    assert a.time_at(10_000) == a.end
    assert b.total == pytest.approx(650)
    race = R.Race((a, b), 2, 4)
    assert race.length == pytest.approx(400) and race.winner() == 0
    assert race.splits() == [(3, pytest.approx(200), pytest.approx(100)), (4, pytest.approx(400), pytest.approx(650))]
    level, share = b.standing(race.length, race.levels())
    assert level == 3 and share == pytest.approx((400 - 100) / 550, abs=0.01), "where the other stood at the finish"


def test_race_window_plays_to_the_result(app, ctx, imported):
    from forever_chronicle.ui import cinematic_race as CR
    char = ctx.repo.list_characters()[0]
    route = Route.load(ctx.repo, char.character_id)
    ding = next(e.occurred_at for e in ctx.repo.events(char.character_id, types=("level_up",)))
    short = R.Runner(char.character_id, char.name, char.class_file, route, {22: route.start, 23: ding},
                     route.start, ding)
    long = R.Runner(char.character_id, "Other", "ROGUE", route, {22: route.start, 23: route.end},
                    route.start, route.end)
    race = R.Race((long, short), 22, 23)
    window = CR.RaceWindow(ctx, race, speed=4)
    window.resize(1400, 800)
    window.show()
    window.timer.stop()                         # driven by hand
    assert [p.driven for p in window.panels] == [True, True]
    assert all(not p.xp_bar.isVisible() for p in window.panels), "a half names only character and level"
    assert ctx.sound.music.active, "the race has its music"
    steps = 0
    while window.result is None and steps < 3000:
        window.advance(0.1)
        steps += 1
    assert window.result is not None, "the race ends with the result screen"
    assert window.r == pytest.approx(race.length)
    assert window.panels[1].ended and not window.panels[0].ended, "the first one finished, the other did not"
    assert window.panels[0].t == pytest.approx(long.time_at(race.length), abs=1)
    assert race.winner() == 1
    window.restart()
    assert window.result is None and window.r == 0 and window.panels[0].t == pytest.approx(long.start, abs=60)
    window.toggle_pause()
    before = window.r
    window.advance(0.5)
    assert window.r == before, "paused"
    window.close()
    assert not ctx.sound.music.active
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)   # gone now, not in a later test


def test_race_dialog_offers_my_characters(app, ctx, imported, monkeypatch):
    from forever_chronicle.ui import cinematic_race as CR
    char = ctx.repo.list_characters()[0]
    # Another character of mine sharing levels 22 and 23 with it (the friend's, here the same character).
    monkeypatch.setattr(CR, "runner_dings", lambda _ctx, cid: {22: 1, 23: 2})
    dialog = CR.RaceDialog(None, ctx, "friend")
    assert dialog.choices and dialog.choices[0][0].character_id == char.character_id
    assert dialog.chosen() == (char.character_id, 22, 23)
    dialog.deleteLater()
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
