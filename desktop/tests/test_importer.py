import copy
import os
import time

import pytest
from conftest import unpack_all

from forever_chronicle.importing.sv_importer import SavedVariablesImporter, check_gap, prepare, read_saved_file
from forever_chronicle.storage.database import Database
from forever_chronicle.storage.repository import PositionPoint, Repository

GUID = "Player-4619-0112A417"


@pytest.fixture
def data(sv_data):
    return unpack_all(sv_data)


def character_id(db):
    return db.conn.execute("SELECT character_id FROM characters").fetchone()[0]


def test_import_addon_fixture(db, data):
    result = SavedVariablesImporter(db).import_data(data, "fixture")
    assert result.status == "ok", result.messages
    assert result.characters == 1
    assert result.imported == 6 and result.duplicates == 0 and result.invalid == 0
    assert result.sessions == 2 and result.gaps == 0

    repo = Repository(db.conn)
    [char] = repo.list_characters()
    assert char.name == "Blind" and char.class_file == "HUNTER" and char.level == 22  # level at the last login
    events = repo.events(char.character_id)
    assert [e.event_type for e in reversed(events)] == [
        "session_started", "quest_completed", "player_died", "level_up", "achievement_earned", "session_started"]
    death = next(e for e in events if e.event_type == "player_died")
    assert death.zone_name == "Ragefire Chasm" and death.map_id is None
    assert death.payload["killer"] == "Taragaman the Hungerer" and death.payload["damage"] == 412  # the death recap
    quest = next(e for e in events if e.event_type == "quest_completed")
    assert quest.payload["title"] == "The Runaway Shipment" and quest.x == pytest.approx(0.4403)

    sessions = repo.sessions(char.character_id)
    first = sessions[-1]
    assert first["end_reason"] == "logout" and first["reload_count"] == 1 and first["played_total_seconds"] >= 74113  # re-based at the level-up


def test_reimport_is_idempotent(db, data):
    importer = SavedVariablesImporter(db)
    importer.import_data(data, "fixture")
    again = importer.import_data(copy.deepcopy(data), "fixture")
    assert again.imported == 0 and again.duplicates == 6 and again.gaps == 0
    assert db.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 6
    assert db.conn.execute("SELECT COUNT(*) FROM characters").fetchone()[0] == 1


def test_gap_detected_when_records_were_dropped(db, data):
    importer = SavedVariablesImporter(db)
    first = copy.deepcopy(data)
    records = first["ForeverChronicleDB"]["characters"][GUID]["streams"]["events"]["records"]
    del records[2:]                              # first import sees seq 1-2
    importer.import_data(first, "fixture")
    second = copy.deepcopy(data)
    records = second["ForeverChronicleDB"]["characters"][GUID]["streams"]["events"]["records"]
    del records[:4]                              # later file only has seq 5-6: 3-4 were dropped
    result = importer.import_data(second, "fixture")
    assert result.gaps == 1
    gap = Repository(db.conn).gaps(character_id(db))[0]
    assert (gap["from_seq"], gap["to_seq"]) == (3, 4)


def test_invalid_records_are_skipped_not_fatal(db, data):
    records = data["ForeverChronicleDB"]["characters"][GUID]["streams"]["events"]["records"]
    records.append({"id": 5, "type": None})
    records.append("garbage")
    result = SavedVariablesImporter(db).import_data(data, "fixture")
    assert result.status == "partial" and result.invalid == 2 and result.imported == 6


def test_newer_schema_is_rejected(db, data):
    data["ForeverChronicleDB"]["schemaVersion"] = 99
    result = SavedVariablesImporter(db).import_data(data, "fixture")
    assert result.status == "rejected"
    assert db.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0


def test_import_file_falls_back_to_backup(db, tmp_path, addon_fixture):
    sv = tmp_path / "ForeverChronicle.lua"
    sv.write_text("ForeverChronicleDB = { [\"schemaVersion\"] = 1, ", encoding="utf-8")  # truncated
    (tmp_path / "ForeverChronicle.lua.bak").write_text(addon_fixture.read_text(encoding="utf-8"), encoding="utf-8")
    result = SavedVariablesImporter(db).import_file(sv, "131324136#1")
    assert result.used_backup and result.imported == 6


def test_import_file_unreadable_is_reported(db, tmp_path):
    sv = tmp_path / "ForeverChronicle.lua"
    sv.write_text("ForeverChronicleDB = os.execute('x')", encoding="utf-8")
    result = SavedVariablesImporter(db).import_file(sv)
    assert result.status == "failed"
    assert Repository(db.conn).import_runs()[0]["status"] == "failed"


def test_unchanged_file_is_skipped(db, tmp_path, addon_fixture):
    sv = tmp_path / "ForeverChronicle.lua"
    sv.write_bytes(addon_fixture.read_bytes())
    importer = SavedVariablesImporter(db)
    assert importer.import_file(sv).imported == 6
    assert importer.import_file(sv, skip_unchanged=True).status == "unchanged"


def positions_of(db):
    return Repository(db.conn).positions(character_id(db))


def test_reimport_writes_only_new_and_grown_points(db, data):
    """Points before the newest one imported last time are left alone; that one (it may have grown) and the new
    ones are written."""
    stream = data["ForeverChronicleDB"]["characters"][GUID]["streams"]["positions"]
    full = list(stream["records"])
    t = int(full[9].split(",")[0])
    stream["records"], stream["nextSeq"] = full[:9] + [f"{t},1413,0.4403,0.5913,,,"], 11   # the newest stands still
    importer = SavedVariablesImporter(db)
    importer.import_data(copy.deepcopy(data), "first")
    first = positions_of(db)[0]
    db.conn.execute("UPDATE positions SET until_at = 1 WHERE occurred_at = ?", (first.time,))   # marks: not rewritten

    stream["records"], stream["nextSeq"] = full[:9] + [f"{t},1413,0.4403,0.5913,{t + 60},,"] + full[10:], 16
    result = importer.import_data(copy.deepcopy(data), "second")
    points = {p.time: p for p in positions_of(db)}
    assert result.positions == 15 and len(points) == 15 and result.gaps == 0
    assert points[t].until == t + 60, "the grown point was updated"
    assert points[first.time].until == 1, "older points were not written again"


def test_reimport_writes_all_points_when_the_stored_seq_is_not_ours(db, data):
    """A last_seq without its point in the database (e.g. merged from another PC's export) is not trusted."""
    importer = SavedVariablesImporter(db)
    importer.import_data(copy.deepcopy(data), "first")
    cid = character_id(db)
    newest = positions_of(db)[-1]
    db.conn.execute("DELETE FROM positions WHERE occurred_at = ?", (newest.time,))
    db.conn.execute("UPDATE positions SET until_at = 1")
    importer.import_data(copy.deepcopy(data), "second")
    assert len(positions_of(db)) == 15 and all(p.until != 1 for p in positions_of(db))
    # A restarted stream (seq below the stored one) is written in full as well.
    Repository(db.conn).set_last_seq(cid, "positions", 500)
    db.conn.execute("UPDATE positions SET until_at = 1")
    importer.import_data(copy.deepcopy(data), "third")
    assert all(p.until != 1 for p in positions_of(db))


HEARTH = "1791000010,1414,0.5357,0.5385,,JH,"            # first sample after a hearthstone: marks, continent place
ARRIVED = "1791000010,1413,0.5200,0.2996,1791000013,,"   # the same second: the place in the zone, no marks
SAME_SECOND = ["1791000000,1413,0.1000,0.1000,,,", HEARTH, ARRIVED,
               "1791000020,1413,0.5300,0.3000,,T,", "1791000020,1413,0.5400,0.3100,,T,"]


def set_positions(data, records):
    stream = data["ForeverChronicleDB"]["characters"][GUID]["streams"]["positions"]
    stream["records"], stream["nextSeq"] = list(records), len(records) + 1


def test_points_of_the_same_second_are_stored_as_one(db, data):
    """The newer place with the teleport marks of either (the addon up to 0.17 wrote such pairs)."""
    set_positions(data, SAME_SECOND)
    result = SavedVariablesImporter(db).import_data(copy.deepcopy(data), "first")
    points = {p.time: p for p in positions_of(db)}
    assert result.positions == 5 and len(points) == 3 and result.gaps == 0
    hearth = points[1791000010]
    assert (hearth.map_id, hearth.x, hearth.y, hearth.until) == (1413, 0.52, 0.2996, 1791000013)
    assert hearth.jump and hearth.cause == "hearth"
    assert points[1791000020].x == 0.54 and points[1791000020].taxi


@pytest.mark.parametrize("first_file", [2, 3])
def test_same_second_points_keep_their_marks_across_imports(db, data, first_file):
    """The file imported first ends at the first or at the second point of the pair; the next import writes the
    newest point imported before again, and with it the other point of its second."""
    importer = SavedVariablesImporter(db)
    set_positions(data, SAME_SECOND[:first_file])
    importer.import_data(copy.deepcopy(data), "first")
    set_positions(data, SAME_SECOND)
    importer.import_data(copy.deepcopy(data), "second")
    hearth = {p.time: p for p in positions_of(db)}[1791000010]
    assert (hearth.map_id, hearth.x, hearth.until) == (1413, 0.52, 1791000013)
    assert hearth.jump and hearth.cause == "hearth"


def test_route_archive_points_of_the_same_second_are_stored_as_one(db, data):
    data["ForeverChronicleDB"]["characters"][GUID]["streams"]["routeArchive"] = {"nextSeq": 2, "records": [
        "1790000000,1413,0.1000,0.1000,,,;" + HEARTH.replace("1791", "1790"),
        ARRIVED.replace("1791", "1790")]}     # the pair lies in two archive records
    SavedVariablesImporter(db).import_data(copy.deepcopy(data), "fixture")
    hearth = {p.time: p for p in positions_of(db)}[1790000010]
    assert (hearth.map_id, hearth.x) == (1413, 0.52) and hearth.jump and hearth.cause == "hearth"


def test_migration_has_the_route_points_written_again(tmp_path, data):
    """Databases up to schema 14 stored two points of one second mixed up (the first one's place, the second one's
    marks). The migration asks for a rewrite, the next import of the character's file repairs the rows, once."""
    import sqlite3
    from forever_chronicle.storage.database import MIGRATIONS, SCHEMA_VERSION
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    for script in MIGRATIONS[:14]:
        conn.executescript(script)
    conn.execute("PRAGMA user_version = 14")
    conn.commit()
    conn.close()
    old = Database(path, tmp_path / "backups")
    try:
        assert old.version == SCHEMA_VERSION
        importer, repo = SavedVariablesImporter(old), Repository(old.conn)
        set_positions(data, SAME_SECOND)
        importer.import_data(copy.deepcopy(data), "first")
        cid = character_id(old)
        assert not repo.needs_rewrite(cid, "positions")
        # The rows as the old importer left them, and the mark the migration sets for a character it finds.
        old.conn.execute("UPDATE positions SET map_id = 1414, x = 0.5357, y = 0.5385, jump = 0, cause = NULL "
                         "WHERE occurred_at = 1791000010")
        old.conn.execute("UPDATE positions SET x = 0.53 WHERE occurred_at = 1791000020")
        old.conn.executescript(MIGRATIONS[14].replace("ALTER TABLE stream_state ADD COLUMN rewrite INTEGER NOT NULL "
                                                      "DEFAULT 0;", ""))
        assert repo.needs_rewrite(cid, "positions")
        result = importer.import_data(copy.deepcopy(data), "second")
        points = {p.time: p for p in positions_of(old)}
        assert result.gaps == 0 and len(points) == 3 and not repo.needs_rewrite(cid, "positions")
        assert (points[1791000010].map_id, points[1791000010].x) == (1413, 0.52)
        assert points[1791000010].jump and points[1791000010].cause == "hearth"
        assert points[1791000020].x == 0.54
        # Once: the next import leaves older points alone again.
        old.conn.execute("UPDATE positions SET until_at = 1 WHERE occurred_at = 1791000000")
        importer.import_data(copy.deepcopy(data), "third")
        assert {p.time: p for p in positions_of(old)}[1791000000].until == 1
    finally:
        old.close()


def test_prepared_file_imports_like_the_raw_data(db, tmp_path, addon_fixture, sv_data):
    """read_saved_file parses and prepares (the background import does that in a worker thread); import_read gives
    the same result as import_data on the raw data."""
    sv = tmp_path / "ForeverChronicle.lua"
    sv.write_bytes(addon_fixture.read_bytes())
    os.utime(sv, (time.time() - 60, time.time() - 60))    # not just written: no wait for the game to finish
    read = read_saved_file(sv, "131324136#1")
    assert read.variables and not read.unchanged and read.size == sv.stat().st_size
    stream = read.variables["ForeverChronicleDB"]["characters"][GUID]["streams"]["positions"]
    assert all(isinstance(p, PositionPoint) for p in stream["records"])
    prepared = SavedVariablesImporter(db).import_read(read)
    other = tmp_path / "other"
    other.mkdir()
    raw_db = Database(other / "test.db", other / "backups")
    try:
        raw = SavedVariablesImporter(raw_db).import_data(sv_data, str(sv), "131324136#1")
        assert positions_of(db) == positions_of(raw_db)
    finally:
        raw_db.close()
    assert {**vars(prepared), "import_id": None} == {**vars(raw), "import_id": None}
    assert read_saved_file(sv, last=SavedVariablesImporter(db).last_seen(sv)).unchanged


def test_route_archive_points_are_imported(db, data):
    char = data["ForeverChronicleDB"]["characters"][GUID]
    char["streams"]["routeArchive"] = {"nextSeq": 2, "records": [
        "1791000000,1413,0.1000,0.1000,,,;1791000100,1413,0.1200,0.1000,1791000200,M,;bad"]}
    prepared = prepare(copy.deepcopy(data))
    result = SavedVariablesImporter(db).import_data(prepared, "fixture")
    points = positions_of(db)
    assert result.invalid == 1 and len(points) == 17
    assert points[1].time == 1791000100 and points[1].mounted and points[1].until == 1791000200


@pytest.mark.parametrize("previous,seqs,gap,new_last,reset", [
    (None, [1, 2, 3], None, 3, False),
    (None, [5, 6], (1, 4), 6, False),
    (3, [2, 3, 4, 5], None, 5, False),
    (3, [7, 8], (4, 6), 8, False),
    (10, [1, 2], None, 2, True),
    (4, [], None, 4, False),
])
def test_check_gap(previous, seqs, gap, new_last, reset):
    result = check_gap(previous, seqs)
    assert (result.gap, result.new_last, result.reset) == (gap, new_last, reset)


def test_a_death_recorded_twice_reads_as_one(db):
    """Addons up to 0.16.0 recorded a death twice where the server sent PLAYER_DEAD twice: the first event has the
    killer, the second (0-2 s later) the corpse run. Both read as one death; real deaths stay apart."""
    repo = Repository(db.conn)
    db.conn.execute("PRAGMA foreign_keys = OFF")      # no character or import rows needed for this

    def death(seq, t, **data):
        repo.insert_event("c", {"id": f"d{seq}", "seq": seq, "type": "player_died", "time": t, "data": data}, 1, 2)

    death(1, 1000, killer="Bruuz", damage=55)
    death(2, 1002, releasedAt=1002, revive="corpse", revivedAt=1060)        # the echo
    death(3, 1100, killer="Hogger")                                         # a real death, later
    death(4, 1200, killer="Raptor", revivedAt=1201, revive="self")          # revived at once (ankh) ...
    death(5, 1202, killer="Raptor")                                         # ... and died again: a death
    deaths = repo.events("c", types=("player_died",))
    assert [e.event_id for e in deaths] == ["d5", "d4", "d3", "d1"], "the echo is folded into its death"
    first = deaths[-1].payload
    assert first["killer"] == "Bruuz" and first["releasedAt"] == 1002 and first["revivedAt"] == 1060, first
    assert repo.count_events("c", "player_died") == 4, "the death count leaves the echo out"
    imported = repo.events_of_imports([1])
    assert [e.event_id for e in imported] == ["d1", "d3", "d4", "d5"]
