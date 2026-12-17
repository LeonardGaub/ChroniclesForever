# Journey Forever – Architecture

```
addons/ForeverChronicle/        in-game addon (Lua, TOC Interface 16001, 16002, 16003, 16100), the CurseForge upload
desktop/                        desktop app (Python 3.12 + PySide6 + SQLite), also the cloud backup and friends
tools/                          CurseForge packaging; the friends' zip (package_for_friends.py); extract/build from the game files (maps, world map, icons, UI
                                skin, zone music; shared setup in db2.py); beta-to-live settings port; sound generation
tests/addon/                    addon tests in a mocked WoW client (Node + fengari)
tests/fixtures/                 SavedVariables written by the addon tests, used by desktop tests
docs/                           designs, spec tools, Phase 0 report, CurseForge texts
probe-results/                  raw Phase 0 data written by the real client (also used by a parser test)
```

## Data flow

```
game events ──► addon module ──► FC:Record() ──► "events" stream ─┐
                                 Storage:Append() ──► other streams ┤  ForeverChronicleDB (SavedVariables)
                                                                   │  written by the client on logout / reload
desktop: wow/paths ──► wow/lua_parser (literals only) ──► importing/sv_importer ──► SQLite ──► UI pages
```

- Every stream record has a per-stream `seq`. The importer compares it with the last imported `seq` to detect
  records dropped by the addon's retention cap (`data_gaps`).
- Events are immutable and de-duplicated by `(character, event id)`. Sessions are updated in place.
- Snapshots (`char.snapshots[name]`, via `Storage:GetSnapshot`) hold what the character has *now*
  (gear; professions only to detect changes). They are replaced over time, and the desktop app mirrors the gear.
- The character key is the player GUID (globally unique in Forever). The desktop app assigns its own UUID.

### Characters shown in the window
Recording always writes to the played character (`FC.char`). Pages read through `Core/View.lua`:
`FC:ViewChar()`, `FC:ViewStream(name)`, `FC:IsViewingPlayed()`. Map, instance and
entrance lookups go through `FC:MapInfo`, `FC:InstanceName` and `FC:StoredEntrance`, so another source's data
counts as well. A new page that reads character data must use these helpers. A stat that needs live state can add
`fromRecord(char)` for other characters. `UI/ViewBar.lua` is the chooser; `FC_VIEW_CHANGED` calls
`page:OnViewChanged()` if a page has one.
Other addons could add characters with `FC:RegisterViewSource` (entries, map/instance/entrance data); none does
since the friends companion was removed on 2026-10-27. Friends are shown in the desktop app only.

### Cloud backup and friends (docs/Cloud_Backup.md)
`desktop/forever_chronicle/cloud_backup.py` copies the addon file, the screenshots and the app database into the
player's folder in a cloud folder (dated copies, newest 30 kept, nothing overwritten) and restores from it;
`ui/backup_runner.py` runs it off the main thread and watches WoW starting and closing; `ui/restore_dialog.py`.
Every other player's folder there is a friend: `importing/friend_importer.py` imports the newest addon copy per
account read-only, `importing/friend_screenshots.py` copies the pictures their records point to.

### Backups and transfer (F-011)
`storage/jsonl.py`: the JSON Lines export/import. To include a new table, add a `RecordType` with its natural key
and merge rule. Columns come from the table itself, so new columns are exported automatically. Records of a
character carry the character's natural key, not the local UUID. `Database.backup` keeps the newest 5 copies
(before migrations, before JSONL imports, daily at start, on demand).

## Addon

| Layer | Files | Role |
|---|---|---|
| Core | `Core/*.lua` | namespace, module registry, event dispatch, storage, diagnostics, registries, view (which character is shown), route rules, `/fj` |
| Modules | `Modules/*.lua` | one file per feature: Character, Session, Travel (zones, hearthstone), Positions, Progress (also how a death ended, the level-up snapshot), Kills (each kill's XP and enemy name), Rares, Pastimes (jumps, fish), Dungeons, Mounts, Professions, Gear, Group (who the player played with), Loot (notable items), Metrics, Screenshots (+ the pure ScreenshotQueue), Moments (the player's own) |
| UI | `UI/*.lua` | Blizzard templates (ButtonFrameTemplate) with icon tabs on the right edge; shared widgets in `UI/Widgets.lua`; one file per page in `UI/Pages/` |
| Locales | `Locales/*.lua` | `deDE` (default) and `enUS` (fallback) |

Rules:
- All game API calls go through `FC.Util.SafeValue` / `SafeValues` / `Plain`. These guard against
  secret values (Midnight rules) and errors. Shared readers: `FC:PlayerMapPosition(mapID)`,
  `FC:CurrentInstanceID()`, `FC:GetLocation()` (Core/Recorder.lua), `Util.ClientBuild()`, `Util.MapType`.
- Handlers run in `FC:SafeCall`. An error is logged and does not break other modules.
- Modules never talk to each other directly. They use `FC:SendMessage` / `module:RegisterMessage`.
- Events the client sends for every unit (`UNIT_SPELLCAST_*`, `UNIT_AURA`, ...) are registered with
  `module:RegisterUnitEvent(event, "player", handler)`, so the client only sends the player's.
- Streams are packed in the saved file and unpacked when they are read: reach them through
  `Storage:GetStream`, `FC:ViewStream` or `Storage.Unpack`, never through `char.streams.x.records` directly.
  A character nobody looked at stays packed and is saved as it was loaded.

### Adding a tracker (a new stat source)

Create `Modules/MyFeature.lua` and add it to the TOC under "Feature modules":

```lua
local ADDON, FC = ...
local L, Util = FC.L, FC.Util
local M = FC:NewModule("MyFeature", { order = 40, defaults = { enabled = true } })

FC:RegisterCapability("my_feature", "CAP_MY_FEATURE", function() return FC.eventStatus.SOME_EVENT == "registered" end)
FC:RegisterEventType("my_event", { icon = "Interface\\Icons\\INV_Misc_Note_01",
  format = function(r) return string.format(L.EVT_MY_EVENT, r.data.value) end })
FC:RegisterStat("my_count", { labelKey = "STAT_MY_COUNT", order = 30 })
FC:RegisterOption({ module = "MyFeature", key = "enabled", type = "toggle", labelKey = "OPT_MY_FEATURE" })

M:RegisterEvent("SOME_EVENT", function(self, _, value)
  if not self:GetSettings().enabled then return end
  FC:Record("my_event", { value = Util.Plain(value) })
  FC:IncrementStat("my_count")
  FC:ConfirmCapability("my_feature")
end)
```

Add the locale keys to `Locales/enUS.lua` and `Locales/deDE.lua`. The overview, chronicle, settings and
diagnostics pages pick everything up automatically. A high-volume data type, such as position samples, gets its
own stream with `FC.Storage:DefineStream(name, cap)`.

### Screenshots
`Modules/Screenshots.lua` listens to `FC_EVENT_RECORDED`, not to game events. Any recorded event type can
request a screenshot through a trigger:

```lua
FC:GetModule("Screenshots"):RegisterTrigger("boss", { eventType = "boss_killed", priority = 3, maxAge = 30,
  identity = function(r) return "boss:" .. r.data.encounterID end })
```

The scheduling rules (priority, merging within 2 s, the shared delay (default 5 s), cooldown and bypass,
minimum gap, maximum age, zone left, taxi and loading screens, capacity) live in the pure
`Modules/ScreenshotQueue.lua` and are covered by `tests/addon/queue_tests.lua`. The desktop app links
records to files by their `fileStamp` (`importing/screenshot_matcher.py`, ±2 s, never guesses on a tie).

### Professions
Professions are only events: `profession_learned` and `profession_rank` (the cinematic shows both as toasts).
`Modules/Professions.lua` keeps a small `snapshots.professions` (name, icon, maximum skill and whether it is
active, per skill line) only to notice what changed. It is read with the Mainline `GetProfessions` /
`GetProfessionInfo` at login and on `SKILL_LINES_CHANGED` / `CHAT_MSG_SKILL`; events come from the diff after a
baseline, so professions known at install are not reported. The recipe list, the skill, the professions page and
`recipe_learned` were removed after 0.15.0: the addon strips them from old saved files, the desktop app skips them
on import (`RETIRED_EVENT_TYPES`, JSONL `RETIRED`) and migration 14 dropped its profession and recipe tables.

### Positions and maps
`Modules/Positions.lua` writes the compact `positions` stream: one string per point,
`time,mapID,x,y,until,flags,instanceID`. Its seq is implicit (`nextSeq - #records + index`), and the stream
uses `Storage:AppendRaw` / `ReplaceLast`. Standing still extends the last point (`until`). In dungeons the
client gives no position, so only the instance ID is stored. Map geometry (each map's rectangle on its
continent) is recorded once per map in `FC.db.maps`, and instance names in `FC.db.instances`.

Instances have no position. Dungeon moments are shown at the dungeon entrance (`FC.db.entrances`: from the
encounter journal, or the last outdoor sample at most 60 s before walking in; otherwise derived from the route by
the same rule: `Route.Entrance` / `Route.entrance`). Points the client reported only with a continent ID are
shown on the smallest known zone that contains them (`Route.ZoneFor` / `Route.view_for`).

A route has hundreds of thousands of points, and the map page is refreshed every second, so nothing there may
go through all points again for a new one (measured on 218,000 points: a rebuild cost as much as reading the whole
route). `Core/Route.lua` reads the points once and continues the list (`Route.Points`); while it does, it keeps an
index of what the page asks about the whole route (maps visited, stretches per map, times with points, entrances),
and `Route.ViewSegments` keeps the shown map's lines and continues them. All of that covers the points that can
no longer change (`Route.Stable`: all but the newest, which is read again because standing still extends it). The
page draws the route up to there once (`page:Redraw`) and every new point only as the route's newest piece
(`page:DrawNewest`, the canvas' second layer); the whole route is drawn again for a choice on the page, a new
event, or when the newest piece has 240 points. The plain functions (`Route.Segments`, `Route.Timeline`,
`Route.ZoneRuns`, `Route.Views`) give the same results for any list; `tests/addon/scenario.lua` compares both.

Desktop: `domain/route.py` handles projection, segments and time lookup (pure, tested).
`domain/maps.py` holds the Classic uiMapID table: art name and German/English names.
`wow/map_art.py` finds map images in one place: `forever_chronicle/maps/<uiMapID>.jpg`, kept in git. They come from the game client itself: `tools/extract_maps.py` reads the local install (`desktop/forever_chronicle/wow/casc.py`, `tools/db2.py`) and draws each map
fully explored, as the game does. Rerun it after a client patch; Forever reworked several zones (Mulgore,
Stormwind, Eastern Plaguelands, ...), so the Classic images do not fit everywhere.
The desktop has no map tab of its own (removed 2026-11-02): `ui/pages/cinema.py` (the Kino tab) shows the whole
journey on the seamless world map (`ui/journey_art.py`) and lists the sessions as chapters to play in the cinematic
mode (`ui/cinematic.py`). All art uses the 1002×668 world-map canvas that game coordinates are normalized to,
which was verified against real Phase 0 coordinates.

### Adding an in-game page
Create `UI/Pages/MyPage.lua` with `FC.UI:RegisterPage({ id, labelKey, icon, order, Create = fn, Refresh = fn })` and
add it to the TOC. Build labels with `FC.UI:Label` / `Header` / `Button`, so they follow language changes, and reuse
the widgets in `UI/Widgets.lua` (icon buttons, toggles, lists, tooltips, `UI:SelectionBorder`, `UI:SearchBox`, `UI:Pool` for
reused regions; `Util.Fold` lowercases umlauts for searching). Read character data
through the view helpers (see above). `UI:ShowPage(id)` opens the window on a page.

### Changing the saved data format
Increase `FC.SCHEMA_VERSION` (Core.lua) and add a migration to `MIGRATIONS` in `Core/Storage.lua`. Then raise
`SUPPORTED_SCHEMA` in `desktop/forever_chronicle/importing/sv_importer.py`.

## Desktop

| Package | Role |
|---|---|
| `wow/` | locate client and SavedVariables (`paths.py`), safe Lua literal parser (`lua_parser.py`), game files (`casc.py`), the event icons (`game_icons.py`), fonts (`game_fonts.py`: Friz Quadrata, Morpheus) and sound effects (`game_sounds.py`) from them (never in git), the cinematic's adventure music (and the race mode's battleground music) from the zones' music (`zone_music.py`, table `zone_music.json` from `tools/extract_zone_music.py`) |
| `importing/` | SavedVariables → SQLite, validation, gaps, `.bak` fallback |
| `storage/` | `database.py` (schema migrations + backups), `repository.py` (all SQL), `jsonl.py` (export/import) |
| `domain/` | pure logic, no Qt: registries `event_types.py` (how events are shown) and `stats.py` (overview statistics); `route.py`, `route_colors.py`, `maps.py` (the map); `cinematic.py` (what a replay announces, deaths, standstills and teleports), `daylight.py` (the light by time of day), `credits.py` (the end credits' numbers), `experience.py` (the XP bar's fill), `race.py` (race mode: shared levels, the played-time clock, the result's numbers) |
| `ui/` | `theme.py` (Classic look, the game's fonts first; the skin from the game's UI textures in `assets/skin/`, built by `tools/build_ui_skin.py`), `motion.py` (page crossfade, hover glow, toasts), `setup_wizard.py` (first start), `widgets.py` (page base class), `cards.py` (home cards and the card list of Chronik), `main_window.py` (page stack, tabs at the bottom, gear menu), `pages/` (one file per page; `home.py` is the start page, `gallery.py` the screenshots), `screenshots.py` (thumbnails, Shot, the viewer with banner, favourite and replay), `cinematic.py` + `cinematic_fx.py` (cinematic mode), `cinematic_credits.py` (end credits), `cinematic_hud.py` (the game's XP bar), `cinematic_log.py` (diagnostics log of the window, logs/cinematic.log), `cinematic_export.py` (the replay as an MP4 video), `cinematic_race.py` (race mode: two driven cinematic halves on one played-time clock, its dialog and result screen; docs/Race_Mode.md), `sound.py` (clicks, alerts, music) |
| `i18n.py` | German (default) / English strings |
| `gold_farms.py` + `gold_farms.json` | the Gold tab's list (`ui/pages/gold.py`): researched gold farming methods with gold an hour, classes and minimum level, shown for the selected character; per method also why it pays, links to guides and videos, and the items that carry the value, each linked to its auction house prices (TSM, by region) and its Wowhead page through the file's `item_links` patterns. Check every link and item id before a new list goes out (YouTube's oEmbed for videos, TSM's public `items.csv` for ids; tradeskillmaster.com itself forbids scripts). The list is collected by hand from guide sites (raise `updated` with every new research); the tab's update button downloads the newest file from the public repository's `main` branch, so a pushed file reaches every app without a release |

### Sound

`ui/sound.py` holds `ctx.sound`: `play(name)` for effects (WAV via QSoundEffect), an app-wide click filter, and
`ctx.sound.music` (QMediaPlayer with fades and `duck(seconds)`). Cinematic mode starts and stops the music and plays
`level_up`, `screenshot`, `event`, `death`, `achievement`, `discovery`, `revive` and `teleport` (`sound.ALL_EFFECTS`;
the last four fall back to the built-in `event`). The Settings tab holds the switches, volumes and the music choice
(the game's adventure music, else the built-in theme, own file, or own folder as a shuffled playlist). The adventure
music is the outdoor themes of `zone_music.ADVENTURE` one after another, every other one from the character's
race's lands (`zone_music.RACE_THEMES`, by `Character.race_file`); the cinematic mode switches playlists
(`music.play(tracks)`: fade out, fade in) at the level-up that begins a new chapter (`zone_music.CHAPTER_LEVELS`:
every 7 levels at first, every 3 at the end). The video
export drives a silent `MusicPlayer(audible=False)` frame by frame and mixes the logged music and effects itself.

- Built-in sounds in `ui/assets/sounds` are synthesized by `tools/generate_sounds.py` (original, no third-party
  audio; needs `pip install -e .[tools]`). Change the script and rerun it rather than editing the files.
- Players can replace an effect with a WAV of the same name in `%APPDATA%\ForeverChronicle\sounds`.
- The game's own sounds (`wow/game_sounds.py`, fileDataIDs from the community listfile) are taken from the install in a
  background thread at start and turned into WAV with `QAudioDecoder` (`sound.install_game_sounds`) into
  `%APPDATA%\ForeverChronicle\game_sounds`. Order: own file, game sound (option `game_sounds`), built-in.
- QtMultimedia ships in PySide6-Addons. Without it (`PySide6-Essentials` only) `sound.AUDIO` is False and the app
  runs silently. `Journey Forever starten.bat` installs PySide6-Addons of the installed PySide6 version once
  (marker `.ready_sound`, optional like the icon packages); if that failed, the app offers the same download at
  start and in Settings (`ui/audio_setup.py`) and restarts itself afterwards. Tests set `FOREVER_CHRONICLE_SILENT=1`; `ctx.sound.played` still records what would have played.

### Self-update (installed app only)

- `updater.py` (no Qt) and `ui/update_dialog.py`. Only the launcher's install
  (`%LOCALAPPDATA%\ForeverChronicle\app`, `updater.installed_root`) updates itself; a git checkout never does.
- At start a background thread reads `releases/latest` of the public repository (GitHub API, no login; offline or
  private repository = no answer, no message). A release counts when its tag is `v<version>` and it carries
  `JourneyForever-<version>-Komplett.zip` plus `<zip>.sha256`; the version is the bundled addon's TOC version, so
  a desktop-only change needs a version raise too (a fourth number like `0.17.0.1` is fine).
- "Jetzt aktualisieren": download into `update\` (checksum checked), unpack only `addons/ForeverChronicle/` and
  `desktop/forever_chronicle/` into `app.new`, close the app. `app.main` then starts
  `python -m forever_chronicle.updater apply <pid> <app>` (cwd outside the app folder), which waits for the old
  process, renames `app` -> `app.old` and `app.new` -> `app` (the old version is put back if that fails; a folder
  opened in Explorer or a terminal blocks the rename), relaunches the app and writes `update\result.json`, which
  the new app shows once. The new addon then goes into WoW through `setup_addon.update_addon`.
- New Python packages are not installed by the updater: a version that needs one installs it itself, like
  `ui/audio_setup.py`.
- Releases: `tools/package_for_friends.py --release` (token from `GITHUB_TOKEN` or git's credential manager; the
  notes are CHANGELOG.md's section for the version).

### Event icons

The desktop shows events with the addon's icons: in the Chronik and Übersicht lists, as round pins on the map
(the addon's pin looks: milestone, danger, normal; they grow on hover and show a small card with the icon, event,
place and time) and in the replay's pins and achievement banner.
`event_types.icon_of(event)` picks the icon as the addon does: the fileDataID recorded with the event
(achievements, professions, mounts), else the type's `icon`. `wow/game_icons.py` finds its PNG in two folders:
- `forever_chronicle/icons/`: the event types' icons, kept in git. `tools/extract_icons.py` writes them from the
  local game.
- `%APPDATA%\ForeverChronicle\icons\`: the per-event icons. After each import `AppContext.extract_icons` takes the
  missing ones out of the local game (`wow/casc.py`, about 2 s, only when one is missing).

`ui/icons.py` turns them into pixmaps. Without numpy and Pillow, or without the game, the per-event icons fall back
to the type's icon and unknown types to their symbol (`EventType.glyph`).

- **New statistic:** call `stats.register(Stat(key, label_key, order, compute, kind, group))` and add the label to
  `i18n.py`.
- **New event type:** call `event_types.register(EventType(...))` with the addon's icon of the type, then run
  `tools/extract_icons.py` so the icon is in `forever_chronicle/icons/` (`tests/test_icons.py` checks it).
- **New page** (for example the map): subclass `ui.widgets.Page`, then add it to `ui/pages/__init__.py`: `MAIN_PAGES`
  (a tab at the bottom) or `MENU_PAGES` (the gear menu). Other pages open it with `ctx.navigate.emit(title_key)`.
- **Database change:** append SQL to `MIGRATIONS` in `storage/database.py`. Never edit a released migration.
  A backup is made before every migration.

## Tests

```bash
cd tests/addon && npm install && npm test      # addon in a mocked client; also writes tests/fixtures
cd desktop && .venv/Scripts/python -m pytest   # parser, importer, UI smoke test
```

Run the addon tests first; the desktop tests read the fixture they produce.
