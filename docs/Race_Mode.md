# Race mode: two runs compared in the cinematic

Agreed with the user on 2026-12-11 (a question round, no code yet). Builds on the friends' characters the desktop
app reads from the cloud folder (docs/Cloud_Backup.md) and the cinematic (ui/cinematic.py). The existing
companions (friends walking along while grouped, at the same real time) stay as they are.

## What it is

A head-to-head race of exactly **two** characters over a **level range**, on a shared **played-time** clock, in
**split screen**. Purposes: who is faster, where each one went, their story moments, later a shareable video.

## Starting a race

- Entry: on a **friend's character** (selected in the sidebar, Kino tab), a "Rennen" button.
- Opponent: a dropdown of **my own characters**, preselecting the one with the most levels in the chosen range.
- Range: **presets** ("whole overlap", "last 5 levels") plus custom **from/to level**. The pickers offer only
  ranges **both runs fully cover** (no DNF case): both have the ding to the start level and to the end level
  recorded.

## Timing

- The race clock is played time: each run starts at its own ding to the start level; time is the route's
  timeline with long breaks left out (`played_time`, GAP_SKIP), the same for both.
- Standstills: the race clock speeds up **only while both** stand still; a lone idle player visibly stands there
  losing time.
- **No pauses**: big moments (level-ups etc.) never stop the race; they go to toasts and side pictures in that
  run's panel.
- One shared speed control (today's speeds) drives the race clock.
- Ends when the **first** run reaches the end level (its ding), then the result screen.

## Screen

- Two panels side by side (each about 8:9), **mine left**, the friend right; each its own camera following its
  run as today (flights, teleports, deaths, zones).
- Each panel keeps: **name (class color) + level**, **toasts + side pictures** of that run. No XP bar, no zone
  titles in the panels.
- Shared race display: the **played-time clock** only.

## Result screen

- Winner banner and race time; where the other stood at the finish (level, how far into it).
- Split table: played time to each level of the range for both, the faster one highlighted.
- Story counts in the range, side by side: deaths, quests, dungeons, zones visited.
- Both full routes of the range on one world map in their class colors.
- No normal end credits after it.

## Sound

- Music: the game's **PvP (battleground/arena) tracks**, extracted from the client like the adventure music.
- Effect sounds from both runs.

## Later

- Video export of a race (both panels side by side, same resolutions as today). Not in the first version.

## How it was built (2026-12-11, branch race-mode)

- domain/race.py: level-ups per character (`dings`), shared levels and presets ("whole", "last": the last 5
  levels), `Runner` (race time <-> the character's own moment through its played-time timeline), `Race` (length,
  winner, splits).
- ui/cinematic_race.py: `RaceDialog`, `RaceWindow` (clock strip on top, two `CinematicWindow(driven=True)` halves,
  controls), `RaceResult`. The halves keep their own opening dive; the clock starts once both are over.
- Choices made while building: a half that flies across the world map (sea crossing, teleport) catches up with the
  clock after the flight instead of stopping the race; the level-up title in a half leaves out "time since the
  level before" (no room, the clock says it); on the result map my route is drawn wide underneath and the friend's
  narrow on top; a range spent on an island in the sky (not on the world map) is drawn on that island's map.

## Open technical points

- Two map views at once: check the frame rate (one GPU view runs ~29-32 fps today, see cinematic_gl.py), maybe
  one shared GL context drawing both halves.
- Where the PvP music lives in the client and its file IDs.
