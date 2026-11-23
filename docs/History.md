# Journey Forever – History

The session notes that used to be the "History" section of `NEXT_STEPS.md`, newest first, kept as they were written
at the time: older entries may describe things that changed or were removed later. The current state is in
`NEXT_STEPS.md`.

### Route points: the cap, and two points in one second (2026-11-22)
- The user: "Reaching step limit again. I dont want to loose anything" (the "Routenpunkte" bar on the addon's
  settings page: 178,566 of 200,000 for the level 60 character, about 6,000 new points a play day).
- Checked on the real saved file and the desktop database (read only): nothing dropped so far (`dropped` 0, the
  route archive empty), no gaps, every point of the file in the database. `Route.Thin` run over the real points
  outside the game (fengari, `Core/Route.lua` alone): of the oldest 20,000 it keeps 14,522, of all 178,566 it
  keeps 112,895; every removed sample lies within 0.0005 map units of the replay; no teleport, mount change, map
  change or stand of 10 s or more removed. So the cap loses nothing to see.
- The user then: "Could we also increase the limit?" The cap is 400,000 now (was 200,000; about 37 more play
  days at this pace). What it costs: the points past 200,000 stay as recorded instead of thinned (about 63-73%
  kept), so the saved file and the map page's memory grow a little faster; the map page parses the archive's
  points too, so its memory grows with the route's length either way (an estimate from Lua's table layout, not
  measured in game: about 0.7 KB a point once the map page was open). Not tested in game at this size.
- Found on the way: 381 pairs of points with the same time (310 on flight paths; 21 teleports, 10 of them
  hearthstones). The extra sample one second after a zone change, a loading screen or a teleport cast
  (`sampleSoon`) falls into the ticker's second. The database keeps one point a second (key: character, time),
  and the upsert updated only until and the marks: the row had the first point's place with the second point's
  marks. All 21 teleports had lost "J" (and "H"/"P"); the first point's place after a loading screen is often on
  the continent map, the second one's in the zone.
- Addon (`Positions:Sample`): a sample in the same second as the last one replaces its record
  (`Storage:ReplaceLast`), with the jump and the cause of either.
- Desktop: `merge_same_second` (storage/repository.py: the last point's place, the marks of any) for the positions
  stream and the route archive; the written part of a file starts at the first point of the last imported
  second; the upsert also sets the place (map, x, y, instance, taxi). Schema 15: `stream_state.rewrite`, set for
  every character's positions; the next import of the character's file writes all its points again and clears
  it (never exported). An unchanged file is still skipped at start, so the repair runs after the next play
  session or a manual import.
- Checked on a copy of the real database: migration, then the real file: 1.5 s for 214,048 points, no gaps, no
  stored point differs from the file, all 21 teleport marks and 10 hearthstones back.
- Left: the settings page's text says a full storage drops its oldest entries, which is wrong for route points
  (they go to the archive); the route archive counts records (2,000), and a trim at logout makes a record with
  fewer than 400 points, so it fills faster than 800,000 points (months away; the desktop keeps every point).
- Tests: the addon's same-second sample (phase 6); pairs in one file, across two imports, in the archive, the
  rewrite after the migration. 287 pass.

### Cinematic: flights (2026-11-16, evening)
- The user: "Yes, chase flights" (after the foreground run: flights 36 fps, seconds at 11-13).
- Where a long frame goes: the window thread sat inside Qt with none of our code running, busy or blocked. Timed
  by phase (tick, drawing starts, drawing ends, composed, swapped) the time lay between the tick's end and the
  start of drawing, and moved into a `glFinish` put at the end of drawing: the graphics card was still at the
  last frame's work. Per drawing part (each closed with a glFinish) the map pictures grew from 5 to 19 ms a frame
  in a flight; the route's lines (114,000) cost 3-4 ms at any zoom.
- The cause: new textures. A new map tile costs the frame about 3 ms a megabyte of pixels (0.33 GB a second on
  the GeForce RTX 3060, WoW closed): 3.5 ms for a 516 px tile, 17-20 ms for a 1284 px one. Tried and no better:
  no mipmaps, mipmaps made beforehand, an existing texture filled again (so not the allocation), BGRA and RGB,
  bands, a pixel buffer, a second thread with a shared context (the frames slow down the same). A compressed
  format (DXT1) is about 30 times cheaper a tile, but would mean shipping the map in another format, larger and
  with visible loss: not done.
- What a flight asked for: its far view runs at 6.7 screen pixels a world unit at 4K, where the 16 px level
  showed some 240 tiles of 516 px (250 MB) at 0.42 of their size; and the dive back in passes 23-40 pixels a
  unit, where up to 28 tiles of 1284 px (6.6 MB each) are in view. 100 MB a second in flights, 1.5-10 in plain
  playback (there a new row of big tiles cost 60-80 ms every few seconds).
- Built: (a) `world_art`: a folder's tiles three times finer than the level below (the 16 px tiles over the 4 px
  base) are also a level at half their size, decoded at half size by the JPEG reader (`image_loader.decode`,
  shrink): levels 8, 16, 40 for the detailed map, 8 and 16 for the painted one. (b) `cinematic_gl`: a tile
  decoded in the background `waits`: its pixels are sent in rows, 60 MB a second (SEND_RATE, FC_GL_SEND; a frame
  of 1/60 s gets 1 MB, 3 ms), the tile begun first, then the one nearest the middle of the view; it is `ready`
  and shown once complete, and its cell keeps the coarser picture until then (`MapBatch.loading`, `on_ready`,
  `WorldArt._settle`). A tile no longer wanted leaves the queue unsent. (c) The whole world's base picture
  (43 MB, 130 ms when a flight first pulled far back; it was also let go and sent again) is sent ahead in frames
  with nothing else to send (`MapBatch.send_ahead`). (d) Textures of pictures lying in a drawn batch are kept
  (the 10 s idle rule now only lets go of a map kept while another shows), and a removed tile's texture goes at
  once. Requests go out nearest the middle first.
- The clouds: half of what had been counted as flights in the test stretch were trips to the island in the sky.
  `CloudCover` drew 90 puffs as two ellipses each with gradients of their own, 180 new gradients a frame: 9.6 ms
  a frame over all flight frames. A puff's shadow and the puff are pictures now (256 px, one pair per shade in
  steps of 1/80, anew when the light changes by 1/64), stretched and drawn at the puff's strength: 1.2 ms. At
  4K the picture differs from the old one by under one brightness step on average (the most: 8 of 255). Puffs
  outside the picture are skipped. Pins: one drawPixmap each instead of save, translate, scale, draw, restore.
- Measured (hidden window, 40 s from 60% of the journey, old and new in turn; the old behaviour by switches in
  the test: no half level, everything sent at once). Two pairs with the machine quiet: flights and sky trips
  30-31 -> 35 fps, their frames over 100 ms 10-11 -> 0, the worst 242-353 -> 80-90 ms. Two pairs with the machine
  busy (plain playback at 36 fps for both): flights 21 -> 28 fps, the worst frame 591-635 -> 100-137 ms, frames
  over 100 ms in the stretch 21 -> 5-7. Megabytes sent 1250-1370 -> 740-780. Sky trips 33 -> 42 fps with the
  clouds baked (same load).
- The price: a tile shows later. From decoded to shown: 0.4 s median, nine in ten within 1 s, the longest 1.5 s
  (old: 20-90 ms). A flight's far view sharpens from the middle outward over about a second.
- The picture: the map at fixed camera places, all tiles in, old against new at 4K: close and at 18 pixels a
  unit identical; at 7.5 (the half level against the 16 px tiles shrunk by the card) a mean difference of 0.4 of
  255, 0.25% of the values off by more than 8; looked at side by side, the same.
- What the wait before drawing is in plain playback (10-12 ms of every frame in the hidden window): the same with
  multisampling 8, 4 and off, so it is not our load on the card; taken to be the pacing of the screen's refresh.
- Not done: a foreground run on the 4K screen with these changes (the hidden window says nothing sure about the
  frame rate there). Left: the bursts' and the marker's glows (a new gradient each frame, a burst ~1.7 ms a frame
  while it lives), the route's lines on the card.
- Tests: the half level (size, place, when it shows), a waiting tile shown only once complete and taken back when
  its texture is let go, the sending order and share. 282 pass.

### Cinematic: the moments that dropped frames (2026-11-16)
- The user asked for another performance review (aim: 45-60 fps at 10x) and then for the three biggest fixes.
  Measured in a hidden window of 4K size behind everything while the user played WoW (frameless, not activated,
  lowered, 4 px of it on screen: fully off screen it never paints), second by second with what was on screen.
  A single average misleads: plain playback already held 58-60 fps, and ten-second averages flipped between 55
  and 7 fps depending on whether a big screenshot fell inside (a first reading that 4x multisampling was 2.5 times
  faster than 8x was wrong: five paired runs showed no difference).
- Overlays were drawn twice: the off-screen stage (`CinemaView.overlay_stage`) also painted its children into its
  own hidden picture on the processor. A big screenshot cost 30-44 ms a frame that way (6-16 fps for its 5.5 s), a
  title 8-16 ms. The stage's updates are off now; `drawForeground` draws the children as before (same picture).
  Big screenshot 48-60 fps, title 45-61.
- Map pictures: each was a scene item, and each switched from QPainter to OpenGL and back (0.1 ms; a flight seen
  from high up shows 90-250). Now `cinematic_gl.MapPicture` is a plain object and one item, `MapBatch`, draws all
  visible ones in one go: 4.5 -> 0.7 ms a frame at a wide view, 2.4 -> 0.5 closer. Pictures match the old drawing
  but for a few pixels at tile seams, which also differ between two runs of the old code (the order tiles arrive).
- Map changes (an island in the sky and back, a jump on the timeline): coming back to the world took 1.2-2.4 s,
  nearly all of it making the route anew (not the map art, as first guessed): every line asked every ghost span
  (6.6 million checks for the main character). Now the map left is kept (`CinematicWindow._kept`: route, pins,
  and the world's pictures where the graphics card draws them; `RouteItem.rest`, `WorldArt.detach/attach`) and
  put back: 3-70 ms. The ghost spans are looked up by bisection, which also takes about a second off opening the
  cinematic.
- Flights still stalled after that. Cause: a burst's rising light (teleport, arrival, revival, the ghost) drew 9
  lines with a new gradient pen each frame, and the graphics card's painter makes a texture for every new gradient
  (~3 ms each, 25-30 ms a frame). The beam is a picture now, drawn once per colour and width (`PinsItem._beam`)
  and stretched; pins drawing during a flight 10.2 -> 4.6 ms a frame. It looks the same but for sub-pixel edges.
- Foreground run (the user: "do your foreground run"): full screen on the 4K screen at 10x, WoW open behind, 80 s
  (45 s from 60% of the journey, 35 s from 95%): 53.3 fps over all; plain 56.8, titles 56.8, big screenshot 57.5,
  flights 36.3 with seconds at 11-13 fps and 15 frames over 100 ms. (A first run landed on the 1080p side screen,
  where the mouse was: a new window opens there. 51.8 fps over all, flights 41.8.) The flights' long frames
  (200-800 ms, a few per flight) are not in our drawing calls; multisampling 8/4/0 and the dashed flight line made
  no difference in paired runs. Their cause is open.
- Open besides: the glows (radial gradients, new each frame); pins as one sprite sheet; decoding tiles ahead
  along the route.
- Tests: batch order and drawing, keeping and putting back the world's pictures, the route and pins kept across
  an island trip, corpse-run lines with overlapping spans. 280 pass.

### Cinematic: detailed minimap world map, 4K speed (2026-11-14/15)
- The user asked to try OpenMap's zoomed-in map (the game's minimap tiles) in the cinematic, then to show only it
  (the fade from the painted map looked bad). `tools/build_minimap_detail.py` bakes `maps/detail/` (base.jpg, 16/,
  40/; ~65 MB, committed at the user's request so friends' packages carry it): the minimap, tinted toward the
  parchment, opaque at every level; `ui/world_art.py`
  shows one picture per 32-unit cell (the finest loaded), the whole base far out, and takes no city maps. Without
  `maps/detail/` the painted map serves as before.
- Water: telling it by the minimap's colour failed (dark green lakes kept, dark meadows cut) and the painted map
  showed through with its own lakes, misplaced coasts and place names. The tool now reads the game's liquid cells
  (WDT MAID → root ADT MH2O) and draws water itself: lakes one blue-grey, the sea blue-grey near coasts fading
  into the painted open sea; lava and slime stay as the minimap draws them; Quel'Thalas (no minimap) stays painted.
- Coasts, second pass (the user: "the water and edge areas still look bad"): OpenMap's land masks (~0.8 units a
  pixel, soft) stopped short of real coasts, so real land faded into a brownish "sea" with its rocks showing
  through; and the open-sea colour, carried in from 14 units off, picked up the painted map's red-brown coastal
  hatching (~25 units wide): a brown halo around every continent. Now the liquid draws the coasts (the masks
  grown ~10 units only keep far-off junk away) and the sea is shaded by its distance from the real coast (dilation,
  square and diamond in turn, at 1 px a unit): light at the shore, deeper by 7 units, the painted sea from 8 to 40
  units, its colour taken only 44+ units off; the sea also goes on past the last minimap tiles.
- Square spots in the sea (the user's screenshot, northern Stranglethorn): water was told by one colour per minimap
  tile, and a tile whose deep water the minimap draws darker than its shallows showed its sea floor as dark land in
  a tile-sized square; the minimap's shallow-water lightening showed neighbouring tiles' differently drawn sea as
  squares too. Now well inside the liquid cells it is water whatever its colour (their bitmaps leave islands out:
  checked on Tirisfal's lake islands), and only lakes get the lightening.
- Unfinished minimap ground (the user: "blend away the flat blocks on the Deadwind rim"): map chunks drawn in one flat
  colour with only hill shading, in stair-edged blocks (Deadwind rim, Feralas, south of Alterac's snow, the
  Plaguelands' north-east). Told by the chunk's colour spread (< 5, grown into neighbours < 8; real ground 14+). A
  first try filled them with the surrounding land's colour: murky smears with rings, worse than before (shown to the
  user). Now each such chunk borrows the texture of a real chunk of about its colour nearby (the flat colour is the
  ground's base colour): a bank of ~118k real chunks (fine detail > 3, not next to a flat chunk: stair edges between
  two flat colours have a wide spread and drew maze lines), the choice by colour + distance, one of the 16 best by
  place; 64-px patches over 32-px chunks, taken up to 16 px off the donor's grid (lined up, a dot grid showed),
  overlapping softly, keeping the block's own hill shading; neighbours' patches near a tile's edges agree. Some
  small blocks stay undetected.
- 4K performance (the user's screen, 2560×1440 at 150%), measured on screen: map one opaque picture per cell;
  vignette only where it darkens; the view masked under the letterbox bars; route layers in premultiplied ARGB
  (an Alpha8 layer drawn scaled converted every frame); the next route layer drawn on a worker thread; settled
  side screenshots drawn once; a layer blended only in the 64-px blocks the route reaches (2–4 % late in a
  journey), pictures of let-go layers reused instead of freed (freeing cost ~10 ms on the window thread). Main
  before: 16–19 fps at 4×, 13 at 10×; after: 30 fps (the cap) at 4×, 25–26 at 10×, late in the journey too.
- Left: some frames still spike while the worker builds a layer (on Windows, Qt calls on the worker hand Python's
  lock back and forth and starve the window thread); a tiled route store would remove the jobs.

### Cinematic: smoother 10× replay (2026-11-13)
- The user found 10× laggy and asked whether route lines need culling. Measured on the user's own database
  (copied, off screen, 1920×1080): at 10× the camera zooms about 1 % per frame, right at the old `LAYER_STEADY`, so
  the old route's layer was dropped and the whole old route drawn directly for seconds (35–50 ms a frame), then a
  new layer drawn in one frame (up to 130 ms). Line culling would not help close up: in cities 0–1 % of the old
  lines lie on top of others closely enough to vanish (far out 45–80 %, where LOD and the whole-map layer serve).
- `RouteItem` (`ui/cinematic_fx.py`) now draws the next layer in steps whenever the shown one drifts off, zoom or
  not, placed ahead of where the camera is heading (`LAYER_LEAD`), begun by how soon the camera would leave
  (`LAYER_RENEW`, hurried within `LAYER_RUNWAY`); the shown one serves scaled up to `LAYER_STOPGAP`. A layer for a
  camera that only moved is copied from the shown one by whole pixels, and only pieces reaching out are drawn
  (`_OldLayer.moved`, pixel for pixel the same). If the camera runs past a layer, the part of the view it misses
  is drawn directly in strips instead of a whole layer at once. The whole map's layer is drawn in the background
  from the start, bevelled joins on the old route halve the cost of dense roads, pins far off screen are skipped.
- Result (frames over 50 ms / over 80 ms): middle of the journey 21 % / 21 → 6 % / 2, at 70 % 21 % / 28 → 2 % / 1.
  Left: teleport and voyage zoom-outs (about 10 frames at 50–90 ms, too fast for any layer) and the cut's snapshot.
- Second pass, same day (the user chose: draw in the background, teleport zoom-outs, a calmer camera at 10×):
  - A thread does not help: PySide6 6.12 holds Python's lock through every Qt drawing call (measured). Instead
    `RouteItem.work(deadline)` draws ahead in the time between frames (`CinematicWindow._route_work`, scheduled after
    each route paint, stops `IDLE_MARGIN` before the next tick); a frame draws ahead only when the camera is about
    to run past the shown layer. The video export keeps drawing within frames.
  - `RouteItem.prepare(views)`: layers for a trip's pull-back, destination and coarse ones on the way (one pixel per
    screen pixel, scales on a fixed ladder `COARSE_BASE`·`COARSE_STEP`ⁿ), asked for when a teleport or a step onto
    the other continent comes within `PREPARE_AHEAD` (`_look_ahead`) and again at its start. While the camera zooms
    too fast for a layer, the shown one serves down to 1/`RUSH_SMALLER`, and the rest of the view comes from a
    coarser layer blown up at most `RUSH_BLOWUP` (prepared, kept in `spare`, or the whole map's).
  - From `CALM_SPEED` (10×) the zoom holds at `ZOOM_OUT_FAST` (not for flights, standstills, deaths), changes
    `CALM_SLOWER` times slower, and a city's frame is at least `CALM_FRAME` = 36 (50 showed the coarse world art
    around Undercity).
  - Result (frames over 50 ms / over 80 ms, 15 s at 10×, user's data): 50 % 20 % / 20 → 4 % / 2, 70 % 21 % / 28 →
    1 % / 1, a sea crossing (89.4 %) 3 % / 9 → 0 % / 0; median frame 22–30 → 17–19 ms. Left: fast pans in towns.

### Cinematic: one screenshot style (2026-11-13)
- The user asked to merge the two styles into one and remove the duplicate code: only level-ups show large and
  pause the replay; the rest go to two columns (left and right, by turns, `SIDE_WIDTH` 0.22 → 0.26); the settings
  choose which kinds show large (option "cine_big_shots", replacing "cine_side_photos"). Side pictures no longer
  slow the replay (`SIDE_SLOW` and its ramp are gone). `PhotoOverlay` and `SideShots` share `polaroid`,
  `draw_paper`, `draw_photo`, `draw_shot_banner` and `shot_tilt`; the window shares `_show_large` for big pictures
  and clicked ones. Alerts always at the top centre. Tests: `desktop/tests/test_cinematic_shots.py`.

### Cinematic: screenshots at the side (2026-11-09)
- The user found the screenshot pauses too long (about 8 s each: slow down, 5.5 s polaroid, speed up; ~60
  screenshots made ~8 minutes of standing still). After 16 questions (`docs/Cinematic_Side_Pictures.md`) the
  replay plays them at the side: `SideShots` in `ui/cinematic_fx.py` (first built as two stacks of two, left
  and right by turns; after the first look the user wanted one pile on the right holding up to five, each one
  under the newest peeking out lower; they fly in from where they were taken and fade after 25 s), queued `SIDE_GAP` apart, `domain/cinematic.is_big` for the moments
  that slow it to `SIDE_SLOW`. Alerts moved to the top centre (the standstill note to the bottom), the camera
  keeps the marker off the right while pictures stand there, a click shows a picture large. Option "cine_side_photos" in the
  settings' cinematic box (on by default; off keeps the old pauses). Tests: `desktop/tests/test_cinematic_side.py`.

### PvP moments (2026-11-04)
- Investigation first: the death recap already named player killers (only the name; the GUID was not kept), kills
  of players need `PARTY_KILL` / the honor message, and battlegrounds replayed badly (a death scene per death, the
  whole battleground raid as companions, the match played at full length on the battleground's own map art).
- The user asked for everything at once, untested ("track the data already"): addon `Modules/PvP.lua` (events
  `pvp_kill`, `duel`, `battleground`, killer details on deaths, match deaths marked, spirit-guide revives),
  `Modules/Group.lua` keeps only the pre-match group inside matches, `Modules/Screenshots.lua` gets the "pvp"
  option (PvP kills and won matches) and no death screenshots inside matches. Desktop: event types, icons
  (`tools/extract_icons.py`), cinematic toasts and `match_spans` (the replay jumps to the match result and on).
  Tests: addon phase 18, `desktop/tests/test_pvp.py`. Open item 9 in `NEXT_STEPS.md` lists what to check.

### Kino tab replaces the desktop map page (2026-11-02)
- User decision: the desktop map page lacked screenshot pins and the replay's moments, and the cinematic mode is
  always better; the addon's map is the place to browse the route. `ui/pages/map_page.py` is gone, with its
  tests (the route projection and dungeon-entrance tests stay in `tests/test_map.py`).
- New Kino tab (`ui/pages/cinema.py`): a banner with the whole journey on the seamless world map
  (`ui/journey_art.py`, route colours, the current spot glowing), the character's title and "▶ Die ganze Reise" /
  "⤓ Video"; below it every session with route points as a numbered chapter (main zone, day, time, length, levels,
  quests, deaths, first screenshot). Selecting chapters lights their route up on the banner; double-click or Enter
  plays them, several together play as one.
- The route colour choice moved to Einstellungen → Kino-Modus. The Chronik's "▶ Ab hier" (or Enter) plays the chosen
  moment from 30 s before it to the end of its session (it replaced "selecting an event moves the map",
  `AppContext.focus_time` is gone). The home screen's card is "Kino" with the journey picture.
- The cinematic window fades in when opened (option "ui_motion").

### Kills and level-up snapshots, data only (2026-11-02)
- The user compared the Road to Sixty addon (installed in `_forever_`, all rights reserved: ideas only) and asked
  for its data, without showing it yet: smoother route lines, a snapshot at each level-up, records, kills with XP
  and name.
- `Modules/Kills.lua`: compact stream `kills` (`time,xp,rested,name`, cap 50,000) from `CHAT_MSG_COMBAT_XP_GAIN`,
  matched with `Util.FormatMatcher` against the client's `COMBATLOG_XPGAIN_FIRSTPERSON` (numbered arguments of other
  languages handled). Stats `kill_xp`, `rested_xp`; Progress adds `quest_xp`, `quest_money`. None is registered,
  so nothing shows them.
- `level_up` data: `stats` (copy), `money`, `gear` (slot -> item string), `professions` (name -> "rank/max"), and
  from Session `playedTotal`, `levelPlayed`. Session's PLAYER_LEVEL_UP handler runs before Progress's (TOC order)
  and keeps the finished level's time for the event.
- Records need no further data except the gear-worn one (an event per gear change).
- Smoother lines (the user said yes afterwards): from zoom 1.5 the in-game map draws each route line as pieces of a
  centripetal Catmull-Rom curve through the drawn points (`Route.CurvePoint`, one piece per 4 screen pixels, at
  most 12), only while every point is drawn and the pieces fit the 5,000-line budget, else straight as before.
  `Route.Glide` names the line it glides on (`curve`), and the canvas moves the marker along the same pieces
  (`Canvas:PlaceMarker`, also after each redraw). Stored points never change; the desktop app stays straight.

### Cinematic tracking: facts instead of guesses (2026-10-30)
- User picked from a brainstorm: record why a teleport happened, how a death ended, riding, the group (with
  friends walking along in the cinematic), a hearthstone toast, notable loot with a clear trash/loot rule, and a
  manual screenshot with the player's own text.
- Addon: route flags `M` (mounted), `H`/`P` (the jump after a long cast: hearthstone/Astral Recall or another
  spell, always with `J`); `player_died` gains releasedAt, revivedAt, revive, reviver (filled in later, also
  across sessions); new modules Mounts (`mount_learned`, first = milestone + trigger "mount"), Group (stream
  `group`: "start,until,name/class/guid;..."), Loot (`item_obtained`, rules in the file header; trigger "loot" for
  epic+; changed the same day at the user's request: epics always, blue gear only from a boss/rare or worn within an
  hour, no greens, no quality setting), Moments (`moment`, `/fj moment`, key binding in Bindings.xml, trigger "moment" without delay or
  cooldown); Travel records `hearth_set`.
- Desktop: schema 13 (positions.mounted/cause, group_stretches); a re-import updates an event's payload (the
  addon fills events in later); deaths and cast teleports come from the data when present, the route heuristics
  stay for older data; new cues and banners, a revival toast, "with Gigel" on boss/dungeon/rare cues, the mount's
  icon on the marker while riding, and friends' markers from their own routes while grouped. Credits lines for
  all of this were built and removed again the same day: the user wants only cool long-term stats in the credits.

### Cloud backup replaces the friends sync (2026-10-27)
- User: plays the same characters on two PCs and found the first answer (a whole two-PC sync with join codes and a
  three-way merge, built the same day and never committed) far too complicated. New rules: back up the screenshots
  and the addon file when the game starts or quits and by a button; a cloud folder chosen by hand; data always both
  local and in the cloud, nothing overwritten; no friend invites; friends back up the same way and the import reads
  everyone's data. Design: `docs/Cloud_Backup.md`.
- User decisions: backup plus manual restore (no merge); the desktop app watches WoW (only while open) and catches
  up at its start; dated copies, newest 30; the app database too; full-size screenshots for everyone; friends only
  in the desktop app, whole addon files (no share settings); the sync lives in the app; the app installs addon
  updates and removes the old companion; the old cloud layout stays until deleted by hand; a banner when my other
  PC has newer data.
- Removed: `addons/ForeverChronicle_Share` (Share module, Teilen settings, friends view), `sync/` (ForeverSync.ps1,
  Einrichten.bat, Abgleichen.bat), `desktop/forever_chronicle/cloud_sync.py`, `tests/addon/dump_friends.js`, the
  share and friends fixtures, addon test phase 13 (phase 12 now tests the alt alone), `docs/Sharing_Design.md`,
  `docs/Friends_Map_Design.md` (friends' routes in game have no source any more).
- The live client appeared on 2026-10-27 (`_forever_`, flavor `wowf`, 1.60.1.70634): added to the known flavors.

### Cinematic: wider flights, softer way into the credits (2026-10-26)
- User: the flight Thunder Bluff → Orgrimmar stayed too close, and the credits came too abruptly with the music
  cut off. Zooming out now has its own quicker time constant (`ZOOM_OUT_SECONDS` 1.8 s, in stays 2.6 s); flights
  go out to 0.78 (was 0.86), fast stretches to 0.87 (was 0.9).
- Credits: `MusicPlayer.play` takes optional (out, in) fades; the adventure music fades out over 4 s and the theme
  in over 3.5 s. The camera pulls back over 5 s (was 4), the map dims over 4 s (was 2.5) and the first line comes
  up after 3.5 s (was 1.2), about when the old music has gone.

### Map tab on the seamless world map (2026-10-26)
- User request: the Karte tab shows the same seamless (OpenMap) world map as the cinematic mode. Every zone,
  continent and Azeroth (new entry in the map list) is a place on it: picking a map or following the player only
  moves the view there, the route crosses from zone to zone, detail tiles load as you zoom or drag, and a city's
  own map lies over it while the marker is in the city. You can zoom out to the whole world from any zone.
- Places the world map does not show (Zephras Isle, maps without geometry) and installs without `maps/world/`
  keep the old per-zone art. `soft_edges` moved from the cinematic into `ui/world_art.py` for both.

### Video export as sharp as the cinematic mode (2026-10-26)
- User compared a frame of the cinematic mode with the same moment of an exported video: photos, chat text and
  titles were much softer in the video. Cause: their screen is 4K at 150 % (2560×1440 logical), so the cinematic
  mode draws at 3840×2160, while the export laid the window out at 1280×720 logical (output size / screen pixel
  ratio) and drew 1920×1080. The HUD and titles were also bigger in proportion than full screen.
- Now the export window takes the screen's logical size cut to 16:9 (`layout_size`) and is drawn with
  `QWidget.render` into an image of its own pixel ratio: the video's size, or the layout's own when that is bigger
  (ffmpeg scales it down with lanczos). Independent of the screen's pixel ratio. 1440p and 4K added, CRF 20 → 18.
- Checked with a real 1080p export of Dorgar's replay: the photo's chat text is as sharp as in the live
  screenshot. ~40 ms per frame at 1080p here (was ~25–30). The map art itself stays soft when close (1002×668
  zone art, zoom 2.4); sharper map art would need upscaled tiles (not done).

### Cinematic: adventure music by level instead of zone music (2026-10-26)
- The zone music switched too often when crossing zones. A plan by stays in one place (switch only for stays of
  10 s real time, flights and day/night kept) was built and rejected by the user the same day, not committed.
- Now one adventure music: the day music of Elwynn Forest, Mulgore, Dun Morogh, the Barrens, Stranglethorn Vale,
  Ashenvale, Tanaris and Stormwind (`zone_music.ADVENTURE`), one theme per chapter, starting again after the last.
  A chapter begins at the levels in `CHAPTER_LEVELS` (1, 8, 15, 21, 27, 32, 37, 41, 45, 49, 52, 55, 58): long
  early, short late, where a level takes much longer. The switch is at the level-up itself (the old theme fades
  out under the fanfare). Dungeons and cities play it too. The option keeps its value `cine_music: "zone"`.
- Theme choice and order are a first pick, not yet listened to in the app.
- Mixed by race (user: "undead should have more undead zones sounds"): `RACE_THEMES` per race token (Scourge:
  Tirisfal, Plaguelands, Felwood; Human: Elwynn, Stormwind; Tauren: Mulgore, Thunder Bluff; ...). Even chapters
  play the race's themes, odd ones the common themes without those; unknown races (Forever's own, if any) get the
  common list. Undead: Tirisfal, Elwynn, Plaguelands, Mulgore, Felwood, Dun Morogh, Tirisfal, ... `Character`
  now carries `race_file` (the column was already there).

### Cinematic: profession toasts, quest pops, zone ambience, flight sounds (2026-10-26)
- User picks from the second brainstorm ("try out the quest pops"): profession progress cfd44de, quest pops
  6123480 (the experimental one, its own commit), ambience and flight sounds together (they share the new
  `LoopPlayer`, the export's mixing and the window's sound methods). The postcards were already there: a
  screenshot flies back to the marker and stays as a small polaroid pin, also through the outro.
- Checked with tests and rendered frames; not yet listened to in the app.
- Professions: `profession_learned` and `profession_rank` are cue types (toast, pin, timeline mark).
- Quests: `Interface\GossipFrame\ActiveQuestIcon` (16 px, `quest_turnin.png`) drawn at 34 px on a dark halo
  and gold glow (burst kind "quest", `PinsItem.quest`: several at once are staggered by `QUEST_STAGGER`).
- Ambience: `AreaTable.AmbienceID` (column 7) -> `SoundAmbience` (DB2 1310628, `AmbienceID[2]` day/night
  SoundKits) -> `SoundKitEntry`; one ~60 s OGG loop per zone and time of day (51 files), in `zone_music.json`
  under "ambience". `AMBIENCE_SETTLE` 2.5 real seconds before a new place's ambience plays; crossfade 2.5 s out,
  3.5 s in. Night from 20:30 to 6:00 (`daylight.night`). Option `cine_ambience`, at the effects' volume.
- Flight sounds, found without the listfile (the sound files have no names in the root): `TaxiNodes`
  `MountCreatureID` = 541 (gryphon), 2224 (wind rider), 3837 (hippogryph), 3574 (bat); `CreatureModelData` rows
  named by their M2 header (Gryphon, Wyvern), `SoundID` column 13 -> `CreatureSoundData` 145 / 85 (column 0 is
  the ID). Aggro calls 551348 / 564754, wing flap 564176, glide 564172. The wind: `SoundAmbience`'s extra kit
  292700 = ten 5 s wind loops, joined into one 44 s seamless loop (`game_sounds.join_loop`).
- Short flights: the wind blows at least `WIND_HOLD` (1.6 s) after take-off, so a flight lasting a moment at speed
  is one call and one gust; landing glide only after `LAND_AFTER` (2 s); no call within `CALL_GAP` (6 s) of a
  landing (connecting flights). Flaps follow the marker's drawn beats (`MarkerItem.take_off`, `pop_beats`).

### Cinematic: opening dive, flights, level-up textures, footprints, smooth own maps (2026-10-26)
- User picks from the brainstorm, "to test them all but may revert them later": one commit each, so each can be
  reverted on its own: opening dive a7d6507, smooth own maps b359622, flights 1f800d4, level-up 60c3de8,
  footprints 67819da. Checked on rendered frames, not yet watched in the app.
- Opening: the whole map (filling the picture) under the character's title, then a straight dive to the first
  point (`INTRO_HOLD`, `INTRO_DIVE`, `_advance_intro`); a jump skips it.
- Sharper maps: the client has nothing sharper (every zone 1002x668 from 256 px DXT1 tiles, used at full size;
  OpenMap's tiles at 16 px per world unit). Own maps (Zephras Isle) were drawn nearest-neighbour (a pixmap item
  ignores the view's render hint): now smooth. Upscaling (Lanczos, Real-ESRGAN) was judged not worth it: little
  gain, 2.5x the disk, or invented detail.
- Flights (built and reverted the same day at the user's request; do not bring them back without asking): the map
  leaned back 30 degrees, drawn flat into a larger picture and shown tilted (a perspective view transform drops
  lines with a point behind the eye: the route, the sky's tint), and on a flight path the frame showed at least
  90x60 world units within a second. Without it, leaving a city by flight path the camera stays city-close for
  a few seconds (5-15x the coarse art's pixels).
- Level-up: `Interface\LevelUp\LevelUpTex` gives the gold line and the golden glow (`tools/build_ui_skin.py`,
  `levelup_line.png`, `levelup_glow.png`); its dark backdrop overlaps other pieces there, so the title keeps its
  soft band. Title tone "level": lines grow from the middle, the glow flares behind; a pillar of the glow rises
  from the player (burst "level").
- Footprints (the last three game minutes walked, alternating, at fixed distances along the route) were built and
  reverted the same day at the user's request. Do not bring them back without asking. Mounts cannot be told
  from the route anyway (Zitter, a Windshaper rogue without a mount, reads at mount speed 11 % of the time).

### Cinematic: alerts in videos, city landings, standstill symbols, cloud trips (2026-10-26)
- Found by rendering Zitter's replay frame by frame (the export's loop, a copy of the data) and looking at the
  frames. Desktop only; the brainstorm's other ideas are not built.
- Standstill symbols: ⏩ and ⏭ are emoji by default, so Qt drew them as blue Segoe UI Emoji tiles (Friz Quadrata
  has neither). Now "▶▶" (faster) and "▶▶|" (skip), plain text symbols in the label's colour like the ▶ button.
  The offscreen platform has no font fallback and shows boxes for all such symbols; judge glyphs on Windows.
- Alerts in videos: a fourth alert pushes the oldest out with `deleteLater()`, which never runs during the video
  export (it runs inside a button's slot, and `processEvents` does not delete). The pushed-out alert stood in the
  video until the end (Oggleflint from Ragefire still shown in Tirisfal hours later). Alerts are hidden first now
  (`CinematicWindow._drop_toast`).
- Arriving in a city by teleport: the city's own map faded in only after landing (0.8 s), so the dive ended close
  up on the coarse world tiles (a huge blurred "ORGRIMMAR" banner). The destination city now fades in during the
  dive (`_update_world`), and a camera cut shows or hides city maps at once (`world_cut`).
- Standstill note: naming only standstills of 5 minutes or more was tried and reverted at the user's request (a
  skipped mob hunt then went by without a word, which felt weird). Every skipped standstill is named again. Most
  last 1-3 minutes (Zitter: 45, median 108 s).
- Standstills are AFK only now (user: early on Zitter's replay 8 minutes of questing were skipped; "it should only
  skip afk periods, where the player has not moved a single yard"). That span (14.10 15:17-15:26, Zephras Isle,
  quest "Al'Aketh Assassins") was a mob hunt: 46 points every 2-10 s, always within the old ~25-yard reach of one
  spot. A walking limit per minute was tried first and replaced. Now a standstill is the same spot (map, x, y)
  for `STILL_SECONDS`: the addon keeps not moving as one sample whose end time it extends (`samePlace` in
  Positions.lua), and any step starts a new one. Zitter: 17 standstills (was 45), Dorgar 15 (was 33); the end
  credits' standing time counts only these. The hearthstone check keeps its own ~25 yards (`CAST_REACH`).
- Cloud trips (user: the clouds must come and go only with the new map under them): the map changed on the first
  frame after the clouds closed and they began to part in the same frame, steepest at the start; live, loading
  the new map makes the next step long (up to 0.1 s), so the new map could show through at once. Now the trip's
  clock restarts after the change (loading time does not count), the clouds stay closed `SKY_HOLD` (0.25 s) and
  part gently (1 - x^1.6). About 0.7 s of closed clouds in all. Old and new code rendered the trips identically
  before this, so the cleanup commits and the city fix had not changed them.
- Clouds redrawn (user: in from the sides to the middle, covering everything; out from the middle first): a front
  of puffs on an ellipse the shape of the picture (`CloudCover`), solid mist behind it, closing to the middle and
  opening outward; its pace is (1 - amount)^0.6, slow at the edges and quick across the middle. The front is
  puffy, puffs further back grow and fade into the mist (an even field of puffs looked like bubble wrap). The
  sky trip's parting curve became 1 - x^1.3. Fully covered: ~0.55 s per trip (measured on the rendered frames:
  no coloured map pixels left), before ~0.66 s.

### Stat tiles, jumps and fish, Zephras Isle through the clouds (2026-10-26)
- Desktop overview: the stats are tiles as in the addon (game icon in a dark square, gold name, white value, two
  per row, each group with its description). Every stat has an icon (`domain/stats.py`); `tools/extract_icons.py`
  bundles the stat icons with the event types' (test: `test_every_stat_has_an_icon_kept_in_git`). Icons only in
  the app: longest session Spell_Holy_BorrowedTime, tracked since INV_Misc_Book_07, quests per hour
  Ability_Rogue_Sprint.
- Addon module `Modules/Pastimes.lua`: `jumps` (post-hook on `JumpOrAscendStart`, the jump key's function; not
  counted while falling, swimming, flying or on a taxi) and `fish_caught` (`LOOT_OPENED` with `IsFishingLoot()`,
  one per catch). Statistics only, shown in the addon and the app. The client's own API docs (CASC,
  `Blizzard_APIDocumentationGenerated`) and LootFrame confirm `LOOT_OPENED`, `IsFishingLoot`, `IsFalling`,
  `IsSwimming`, `IsFlying`; the jump binding's file was not found, so the hook is unverified in Forever. User
  check: `/run hooksecurefunc("JumpOrAscendStart", function() print("jump!") end)`, or jump and watch the tile.
- Zephras Isle (UiMap 2521) is a world of its own (MapID 2991, UiMapAssignment); the world map 947 has no part for
  it, so the game places it nowhere. Recorded trips: a portal up from Orgrimmar (Cleft of Shadow), Thunder Bluff or
  Hillsbrad to one spot (0.62, 0.73), and down from the south edge onto north Mulgore or Hillsbrad after an
  11-17 s loading screen. User decision: no invented place for the island; the cinematic shows these trips
  through the clouds (`maps.SKY_ISLANDS`, `_SkyTrip` in ui/cinematic.py, `CloudCover` in ui/cinematic_fx.py).
- Seamless world map, cities: OpenMap's baked tiles leave the cities to its own city maps (Orgrimmar is a
  transparent hole, the banners of Undercity, Thunder Bluff, Darnassus are blurred out), and the app shows a
  city's map only while the player is inside, so from outside they looked blurry. `tools/build_world_map.py` now
  bakes each city as the Classic zone map paints it into the tiles: its zone's map inside the frame (OpenMap's
  MapEdge), the neighbouring zone maps where that ends, Durotar mirrored into the rest of Orgrimmar's hole, and
  the zone's name banner (OpenMap's MapBanner) on top, placed by UiMapAssignment (`map_rects`). Rebuilt: 27
  tiles round the six cities and base.jpg changed. Stormwind's north-west corner (outside Elwynn's map) stays a
  little soft.

### Desktop: the game's UI textures, motion, first-start wizard (2026-10-19)
- User picks from the brainstorm. Skin: `tools/build_ui_skin.py` reads Classic UI textures from the install and
  composes them (Pillow) into nine-slice pictures in `ui/assets/skin/` (in git, 21 files, ~340 KB): dialog frame on
  marble (panels), tooltip border in silver/gold (cards, group boxes, tooltips, menus), UI-Panel-Button
  up/hover/down/disabled plus a gold-bordered "selected" one (checkable buttons that are on), the character
  frame's hanging tabs for the bottom tabs, Common-Input-Border (its top 20 px) for fields, UI-CheckBox, the slider
  gem and UI-Background-Rock for the window. `theme.SKIN_STYLESHEET` is appended when the pictures exist and makes
  plain widgets transparent, so panels show through. The cinematic controls opt out (`border-image: none`).
  Form pages (Import, Einstellungen, Diagnose; `Page.scrollable`) now sit in a scroll area, since the frames are
  thicker; pages hear `Page.leave()` when the window shows another one.
- Motion (`ui/motion.py`, option `extra.ui_motion` under Einstellungen → Oberfläche): page changes crossfade
  (snapshot over the new page, 200 ms); buttons, tabs and clickable cards get a gold drop-shadow glow easing in and
  out (180 ms, only while shown); after an import with new events (`AppContext.imported`, import_ids;
  `Repository.events_of_imports`) a toast per character slides in at the top right (highest level, else an
  achievement/dungeon/rare/zone, else the number of entries).
- First-start wizard (`ui/setup_wizard.py`): welcome + language, game folder (auto or chosen), addon installed and
  its version against `setup_addon.bundled_addon()` (repo or friends' package; installs/updates with
  `install_addon`), saved files per account + import now + automatic import, summary. Opens by itself while no
  character exists and `extra.setup_done` is unset (`AppContext.needs_setup`), before the sound offer; also under
  Datei → Einrichtung and from the home screen's new "Erste Schritte" card (shown while there are no characters).

### Cinematic: the game's experience bar (2026-10-19)
- User request. A player frame (portrait, level, health/mana) top left was built and removed again the same day at
  the user's request, with what only it needed (the addon's `info.sex`, the race portraits and unit frame
  textures). The top bar shows name and level as before. Do not bring the portrait back without asking.
- XP bar (`ui/cinematic_hud.py`) in the bottom letterbox bar, as the game draws it: its frame with twenty bubbles
  (`skin/xp_frame.png`, 1024×15, from UI-MainMenuBar-Dwarf's four pieces) over UI-StatusBar in the game's purple
  (`skin/xp_fill.png`, 0.58/0/0.55), with "EP: 11510 / 27300" on it (the points count along as the fill glides; a
  level-up fills up, flashes and wraps). Width 1024 × bar/72 (clamped). `domain/experience.py` `values(t)`: exact
  from the addon's minute samples (the "metrics" stream, imported since now: table `metrics`, migration 11): a
  level's size is the experience between its level-ups; the bar as last seen (`info.xp`/`xpMax`/`xpAt`, new in the
  addon, columns `xp`, `xp_max`, `xp_at`) starts and sizes the current level; other levels use the Classic XP table.
  Without samples (friends): the share by playing time between level-ups ("EP: 42 %"), nothing in the level still
  going. Rested experience is not recorded (blue part not shown).
- Addon (0.15.0, not uploaded): `Progress.lua` saves `info.xp`, `xpMax`, `xpAt` on every XP change and at login;
  companion 0.14.4 shares them. Copied to the game folder and hash-checked. Until the next login with this version
  the current level's bar is only known from level-ups inside the samples.

### Cinematic: fly-to teleports, time of day, end credits, the game's sounds (2026-10-19)
- User picks from a brainstorm. All desktop only; options in Einstellungen → "Kino-Modus" (`extra.cine_daylight`,
  `cine_credits`) and "Klänge aus dem Spiel" (`extra.game_sounds`), all on by default.
- Teleports fly (seamless world map): `domain/cinematic.teleports` finds steps much faster than any mount, longer than
  ~450 yards, with at most 120 s (a loading screen) between. A jump to the other continent counts only after
  standing ≥ 5 s before it (hearthstone cast); otherwise it is a boat/zeppelin and keeps the sea crossing. The flight
  reuses `_Voyage` (kind "teleport"/"spirit"): arcane swirl, camera out until both ends fit, a comet on a dotted arc,
  a flash on arrival, the game's teleport sound. The ghost's release to the graveyard flies as a pale wisp. On the
  user's data: 4 hearthstones, 3 of them to the same inn (Crossroads), one from Tirisfal across the sea.
- Fog of war was built the same day and removed again at the user's request (a dark cloud picture over the world
  map that the route uncovered). Do not bring it back without asking.
- Time of day (`domain/daylight.py`): keyframes by the recorded local hour (night 21.5–5, dawn 6, dusk 19.5),
  multiplied onto the map art (`SkyItem`, z 1; route z 2, pins and marker above keep their colours).
- End credits (`domain/credits.py`, `ui/cinematic_credits.py`): at the end the camera pulls back over the whole route
  (never past the world map), the map dims, the music switches to the chosen theme, credits roll (playtime, level,
  km on foot and in flight, teleports, standing time, longest zone, zones, discovered, dungeons, quests,
  achievements, rares, bosses, screenshots, deaths, most frequent cause) with the screenshots drifting by, and end on
  a "Journey Forever" card. Distances use continent widths of 36,800 (Kalimdor) and 40,741 (Eastern Kingdoms) yards
  (community map data, an estimate). Dungeons are instances with a boss kill only: "Ruins of Lordaeron" (Undercity)
  is an instance too and neither its music nor its entrance tells it apart. The export keeps recording until the
  credits' last card has stood (`credits_seconds`); a whole replay's video gets ~45 s longer.
- The game's sounds (`wow/game_sounds.py`): levelup.ogg 567431, iquestcomplete.ogg 567439 (event chime),
  achievmentsound1.ogg 569143, ignewtaxinodediscovered.ogg 567497 (discovery), iuiinterfacebuttona.ogg 567481
  (click), resurrection.ogg 568667 (revive), teleport.ogg 569735. Names via the wago.tools listfile API
  (`https://wago.tools/api/files?search=...`); the root file in this client has no names for sounds. Death and
  screenshot keep the built-in bell and shutter (the game has none). Not heard yet by the user.

### Desktop UI: home screen, gallery, card lists, the game's fonts (2026-10-16)
- User request after the brainstorm. Home screen (`ui/pages/home.py`) with four cards: last session (time, levels,
  a game icon with a count per kind of moment, its screenshots, ▶ Rückblick and ⤓ Video), gallery (newest
  pictures, favourites first), map & replay (the last session's route drawn on its zone map, ▶ everything),
  characters (mine and friends'; a click shows that character). The tab wall became a page stack: tabs Start,
  Übersicht, Chronik, Galerie, Karte, Berufe at the bottom (Ctrl+1 ... 6), Import/Einstellungen/Diagnose in the
  gear menu (the Import tab was mostly redundant with auto-import). Cards use `ctx.navigate` / `select_character`.
- Gallery (`ui/pages/gallery.py`): tiles grouped by session (default), zone, level or type; stars for favourites
  (new table `screenshot_favorites`, database migration 10, also in JSONL exports); only-favourites filter. The
  viewer (`ui/screenshots.py`) is shared with the Chronik: full picture under the cinematic's achievement banner,
  ← →, F star, Enter / "Wiedergabe ab hier" (cinematic from 2 min before the picture to the end of its session).
- Chronik and Berufe are card lists (`ui/cards.py`, a delegate-drawn QListWidget): day headings, game icon, gold
  title, grey detail, thumbnail on the right, gold/red bar for milestones/deaths. Berufe: a card per profession
  (icon, skill bar, rank, recipe status; click filters), recipes grouped by profession and category with their
  game icons (profession and recipe icons are now extracted after each import too).
- Fonts: `wow/game_fonts.py` takes Fonts\FRIZQT__.TTF and MORPHEUS.TTF (named in the root file) into
  `%APPDATA%\ForeverChronicle\fonts` and loads them at start; Friz Quadrata for headings, buttons, tabs, lists;
  Morpheus for titles. Labels need `theme.font_css` (the app style sheet wins over setFont).

### Cinematic mode: deaths, camera, zone music, standstills, video export (2026-10-16)
- User requests after a brainstorm. Deaths: the replay slows down before a death and holds 1.4 s on a dark red
  title (name, "Gestorben", place) while the world turns grey-blue (`CinemaView`, a QGraphicsColorizeEffect;
  Qt has no saturation blend mode). The body is a headstone, the ghost a wisp, the corpse run a pale dotted line;
  rising light at the graveyard and when coming back to life. The addon records only `player_died`, so
  `domain/cinematic.death_spans` reads release (first teleport within 6 min, or leaving the dungeon) and revival
  (back within ~60 yards of the body; spirit healer: 30 s; resurrected in place: when moving on) from the route.
  On the user's data: release ~8 s after dying, back 20–80 s later.
- Camera: calmer follow (time constant 0.45 s, marker kept within 30 % of the middle) and a slight automatic zoom
  (0.86× on flight paths, ≤0.9× when racing, 1.07× near moments/standing/dead; 2.6 s time constant). The user
  asked for "not too much".
- Zone music from the game: `tools/extract_zone_music.py` writes `desktop/forever_chronicle/zone_music.json`
  (UiMapAssignment → AreaTable[9] ZoneMusic → ZoneMusic.Sounds day/night → SoundKitEntry; fileDataIDs 1957219,
  1353545, 1310254, 1237435). Those tables have encrypted sections of unreleased rows: `casc.read_fdid(...,
  zero_encrypted=True)` and `db2.py` skip them. 52 zones, 34 dungeons, 125 MP3 files (~114 MB in total); the app
  takes the ones a replay needs into `%APPDATA%\ForeverChronicle\music\` (background thread). Ironforge and
  Undercity have no zone music in the table (keep the previous music). Switch after 2.5 s in a zone. Option in
  Settings ("Musik der Gebiete aus dem Spiel", `extra.cine_music`). Rerun the tool after a client patch.
- Standstills (`still_spans`: ≥90 s within ~25 yards): normal, 8× faster (default) or skipped; button and key S,
  `extra.cine_still`. Moments inside them are always shown. The user's main character has 4.7 h of them.
- Video export (`ui/cinematic_export.py`): "⤓ Video" in the cinematic controls and on the map page. Renders the
  window off screen frame by frame (30 fps, 720p/1080p, ~25–30 ms per frame) into ffmpeg (H.264), mixes music and
  effects with numpy (AAC). ffmpeg from `imageio-ffmpeg` (new dependency); the dialog offers to install it where
  missing, since the friends' launcher was being changed by another session at the time.

### Game icons on the desktop (2026-10-16)
- User request: the desktop shows events with the addon's icons. `EventType` got the addon's `icon`, `highlight`
  and `pin_icon`; `event_types.icon_of` prefers the fileDataID recorded with the event, as the addon's `getIcon`.
- Shown in Chronik and Übersicht (20 px), as round map pins with the addon's looks (`ui/icons.py` PIN_LOOKS) and
  in the replay's pins and achievement banner. Map pins grow on hover and show a small card (icon, event, place,
  time; `map_page.event_tooltip`). The symbols stay as the fallback.
- The 13 type icons are PNGs in `desktop/forever_chronicle/icons/` (`tools/extract_icons.py`). Per-event icons
  go to `%APPDATA%\ForeverChronicle\icons\` after each import (`AppContext.extract_icons`, `wow/game_icons.py`);
  the user's 7 took 1.6 s, including Forever's own recipe icon 7808148.
- `casc.py` moved from `tools/` into `desktop/forever_chronicle/wow/`. numpy and Pillow are now main dependencies;
  `Journey Forever starten.bat` installs them once on friends' existing setups (marker `.ready2`), and starts the
  app anyway if that download fails.

### Map images from the game client (2026-10-16)
- Cause of the offset routes (Dorgar's Mulgore, 2026-10-15): the coordinates were right, the desktop art was
  wrong. Forever reworked Mulgore, so the Classic image differs from what the game draws (lake shape, roads,
  labels; not a shift or scale). Confirmed with the user's own character there.
- New `tools/extract_maps.py` (with `desktop/forever_chronicle/wow/casc.py` for the local CASC storage and `tools/db2.py` for WDC5
  tables) draws every map with art as the game does: base tiles (UiMapXMapArt -> UiMapArtTile) plus all
  exploration overlays (WorldMapOverlay/WorldMapOverlayTile, cut like Blizzard's MapExplorationPin). The DB2
  files have no names in the root file; their fileDataIDs are constants in the tool. Product
  `wow_classic_beta`, build 1.60.1.70425.
- The 60 images replaced the 52 Classic ones in `desktop/forever_chronicle/maps/`, now the only map folder (user
  decision): the app no longer looks in `%APPDATA%\ForeverChronicle\maps`, and the Import tab's
  "Kartenbilder importieren" (Classic zip) is gone, with the art names in `domain/maps.py`. Old copies left in
  that AppData folder (the user's, friends') are ignored and can be deleted. Background: Claude's shell runs inside
  the Claude app package, so its writes to AppData are redirected and never reach the user's programs. Changed against Classic: Mulgore, Stormwind,
  Eastern Plaguelands, Redridge, Alterac (Dalaran), Undercity. New: Zephras Isle (2521), Darkspear Islands
  (2524), 2482, 2548, 2652, 2665, and the extra continent maps 1463/1464. World and continents match Classic,
  so `CONTINENT_ON_WORLD` stays valid. Rerun the tool after a client patch.

### Cloud folder holds player data only (2026-10-15)
- User decision: the code lives in git, so the OneDrive cloud folder keeps only `players\`. The `addon\` and
  `tools\` folders there and `tools/publish_to_cloud.py` were removed.
- Sync script version 2: `config.json` has a `repo` field (the local clone). Each run updates the script from
  `<repo>\sync` and installs a newer addon from `<repo>\addons`, so a `git pull` is the whole release step for
  the friend group. Setup runs from `<repo>\sync\Einrichten.bat`; it reuses the old cloud folder or finds
  "Journey Forever Cloud" in OneDrive (also under `Shortcuts\`), else asks, and stops an older running loop.
- A config without `repo` (set up with version 1) keeps syncing player data but looks for no updates: Gigel has to
  run `sync\Einrichten.bat` from his clone once.

### Map route work, addon 0.15.0 and dungeons (2026-10-14/15)
- Slash command `/fj` (was `/fc`), `/fjshot` (was `/fcshot`).
- Map page: the route is painted up to the shown moment, with a "last 15 minutes" toggle (fading trail), colours
  by level / session / one colour plus a legend, a timeline slider (zone bands, event ticks, breaks collapsed),
  a gliding marker, and route detail that follows the zoom (canvas draws again for the visible area).
- Route archive: when `positions` is full, the oldest points go through `Route.Thin` into `routeArchive`
  (400 points per record). Thinning keeps every dropped sample within 0.0005 map units of where the replay shows
  the player, so replays look the same. The desktop importer reads the archive too.
- Desktop: cinematic mode (`ui/cinematic.py`, `domain/cinematic.py`) with screenshots, opened from the map
  page. The desktop route now breaks at teleports like the addon. The user wants screenshot features in the
  desktop app because the addon cannot load the image files.
- **Load test result (2026-10-14): the client refuses saved files with too many distinct constants.**
  400,000 unique strings failed with "constant table overflow" (Lua limit ~262,143 per chunk), and the whole
  file is dropped. Fix: schema 2, streams are packed in the saved file (`Core/Storage.lua`, "Packing"): compact
  records 400 per string, table records 100 per string as Lua text, which is only compiled after a plain-data
  check, in an empty environment. Unpacked on load (own characters) or on first use (friends, `ViewStream`),
  packed after every PLAYER_LOGOUT handler (`Core.lua`). The friends share is packed the same way
  (share format 2). Desktop importer: `unpack_stream`, SUPPORTED_SCHEMA = 2. The test addons are deleted.
  Backups of the saved files before the first packed save: `SavedVariables\*.lua.before-0.15.0`.
- Friends with an older companion see packed data as empty until they get the new companion: release the main
  addon and the companion together.
- Friends' routes on the map: written down in `docs/Friends_Map_Design.md`, not built.
- Dungeons (2026-10-15): `Modules/Dungeons.lua` records `boss_killed` and `dungeon_completed` (first kill of the
  last boss: journal's last encounter, else the dungeon finder's boss list) with a screenshot trigger
  "dungeon". It also probes each dungeon passively into `FC.db.dungeonProbe` (`/fj dungeon`).
  **Open:** after the user's next dungeon, read the probe from the saved file and decide the dungeon map per
  `docs/Dungeon_Maps.md` (option 1 real path if a position exists, option 2 boss-run view otherwise).
  Check there that the journal's encounter IDs match ENCOUNTER_END (probe field `encounters`).
- The desktop cinematic mode has a timeline bar (mouse-activated), speeds, and slows down before screenshots.

### Version notes up to 0.14 (2026-10-14)
- Spec: `ForeverChronicle_Feature_Spec_v1.3.docx`. Architecture and extension guide: `ARCHITECTURE.md`.
  Phase 0 results: `docs/Phase0_Compatibility_Report.md`.
- **Addon v0.3.1** (`addons/ForeverChronicle/`), installed and hash-verified in
  `_classic_beta_\Interface\AddOns\ForeverChronicle`. Modules:
  - Character, Session (silent /played) and Progress (level, quest, death, achievement)
  - Travel (known zones and discovery after dwell)
  - Positions (route points every 2 s by default, choices 1/2/5/10 s, cap 100k; old default 10 s migrated once via settings rev; map geometry)
  - Screenshots (queue, shared delay default 5 s, cooldown, on-screen countdown hidden before capture,
    test screenshot follows the delay, `/fcshot`)
  - Window tabs: Übersicht, Chronik, Screenshots (list), Einstellungen (sections: Allgemein, Route, Screenshots), Diagnose.
- **Addon v0.4.0: in-game map (user request "map part inside the game"):** a new Karte tab in the addon window
  (820×700; the window resizes per page).
  - Map art comes from the client (`C_Map.GetMapArtLayerTextures`) plus explored overlays (`C_MapExplorationInfo`).
    These APIs have NOT been verified in Forever yet; if missing, a plain area with the map name is shown.
  - Route lines use `CreateLine` with decimation. There are event icons, a marker, map and session cyclers,
    a slider, play/pause, 1/2/4/10× speeds and Live mode (follows the newest point; a map picked by hand stays).
  - Clicking a Chronik row jumps the map to that moment (`UI:FocusMap`).
  - Shared route logic lives in `Core/Route.lua` (cached incremental parsing, same rules as `desktop/domain/route.py`).
  - The desktop app stays for the full history (the addon keeps ~55 h of route) and for screenshots.
- **Addon v0.5.0: UI overhaul (user: "use icons more, reduce text"):**
  - One fixed window size, 820×670, for all pages (user request).
  - Icon tabs on the right edge (`page.icon`; "portrait" = player portrait). Names are in tooltips.
  - Übersicht uses tiles (icon + value, name in tooltip); stat icons come from `RegisterStat{icon}`,
    stream icons from `DefineStream(name, cap, icon)`.
  - Screenshots and Diagnose use status icons (ReadyCheck textures). Settings section headers get icons.
  - Map: page-arrow cyclers, icon toggles, play arrow with glow, live eye.
    Zoom: mouse wheel at the cursor up to 6×, drag to pan, right-click to reset (`MapCanvas` content layer).
  - New option "Interface für Screenshots ausblenden" (default off; `SetUIVisibility`/`UIParent:Hide`;
    skipped in combat; always restored on confirmation, failure or after 1.5 s).
  - Not yet seen in game: whether all icon/texture paths exist in Forever (missing ones show a question mark).
- **Addon v0.6.0: overview reworked after user feedback ("only icons is not readable"):**
  - Full name with last name ("Blind Bullseye" = `UnitName` second value), XP bar with rested XP, gold.
  - Stat groups with heading and short description (`FC:RegisterStatGroup`): Aktuelle Sitzung, Spielzeit,
    Fortschritt. Tiles show icon, name and value.
  - Reloads and levels-gained tiles removed. New stats: kills (`PARTY_KILL`, counts group killing blows too)
    and XP earned (`PLAYER_XP_UPDATE` deltas, wraps across level-ups). Neither event is verified in Forever yet.
  - Character model (PlayerModel, drag to rotate) with 19 gear slots like the Classic character window
    (quality borders, item tooltips).
  - Storage bars moved to Einstellungen (own section).
- **Addon v0.7.0: rare kills (user request).**
  - The `Rares` module remembers rares and rare elites seen as target, mouseover or nameplate, by GUID.
    `PARTY_KILL` of one of them records a `rare_killed` event (name, NPC ID). If the GUIDs are secret, the dead
    rare target is used instead.
  - New stat "Seltene Gegner". New screenshot trigger "rare" (on by default, priority 3, skips the cooldown like
    level/achievement; `/fcshot rare on|off`). The desktop shows the event and the stat.
  - `PARTY_KILL` is still unverified in Forever.
- **Addon v0.8.0: graphs under the character (user request).**
  - The `Metrics` module writes the compact `metrics` stream (time,xp,kills,money,level), sampled every 60 s
    and only when something changed.
  - The graph registry `FC:RegisterGraph` provides XP / kills / quests / gold per hour over the last 12
    played hours (taken from sessions). Bar graph widget in `UI/Graph.lua`; switch with the arrows; the choice is
    saved in `settings.overviewGraph`.
  - The screenshots stat tile was removed (addon and desktop). Storage bars are in 3 columns on the settings page.
  - The desktop app does not import the metrics stream yet (possible later: graphs over the full history).
- **Addon v0.9.0: minimap button (user request).**
  - Classic round button (`UI/MinimapButton.lua`). Left-click opens the window, right-click the settings; drag
    to move it (the angle is saved). Option under Allgemein (on by default).
  - The settings page is now scrollable (content height computed from the last storage bar).
- **Addon v0.10.0: professions and recipes (spec F-008).**
  - New module `Modules/Professions.lua` and the new snapshot area `char.snapshots` (`Storage:GetSnapshot`).
  - New in-game tab "Berufe": professions with skill bar and rank, plus recipes grouped by category with search
    and capture status. The command `/fc professions` refreshes and lists them.
  - Chronicle events: profession learned, rank trained (e.g. Experte), recipe learned (`NEW_RECIPE_LEARNED`).
    Overview stat "Bekannte Rezepte".
  - Desktop: migration 5 (`professions`, `recipes`, `recipe_categories`), import of the snapshot, and a new
    "Berufe" tab with a profession table and a recipe table (profession filter and search). Stat "Bekannte Rezepte".
  - Not yet seen in game: `NEW_RECIPE_LEARNED`, `SKILL_LINES_CHANGED`, `C_TradeSkillUI.GetCategoryInfo`, and
    whether `GetBaseProfessionInfo` reports the window's profession. To check, open the Lederverarbeitung window
    once and look at the Berufe tab.
- **Addon v0.10.1 (user requests).**
  - Recipe names are shown in the item quality colour of what they create (in game and desktop). The recipe format
    is now v2 `recipeID,categoryID,icon,quality,name` (`recipes.format = 2`). Quality comes from the output
    item's hyperlink colour or from `C_Item.GetItemQualityByID`, and is empty for enchants. Desktop migration 6
    adds `recipes.quality`. v0.10.0 data (format 1) is still readable.
  - Map replay always opens the zone, not the continent. The real data had a few points with continent IDs
    (1414/1415, recorded between zones). `Route.ZoneFor` / `Route.view_for` map them to the smallest known zone
    containing them. Projection now also works from continent to zone, and following switches whenever the zone
    changes. A map picked by hand stays until then.
- **Addon v0.10.2: dungeon moments at the entrance (user request).** The client gives no position inside
  instances, so dungeon points and events (Chronicle click, pins, playback marker) are shown at the dungeon
  entrance, with the notice "am Eingang gezeigt". Entrances are kept in `FC.db.entrances`:
  - `journal`: `C_EncounterJournal.GetDungeonEntrancesForMap` and `EJ_GetInstanceInfo` (10th value = instance
    ID), queried once per zone. Not yet confirmed to exist in Forever.
  - `walked`: the last outdoor sample at most 60 s before entering, skipped for dungeon-finder groups.
  - Older data: derived from the route by the same rule (`Route.DerivedEntrances` / `Route.entrance`).
  - Desktop: migration 7 `instance_entrances`; `EventRow.instance_id`.
  - Dungeon maps: art can be shown later (the Classic dungeon maps have uiMapIDs), but without positions inside
    instances only as a picture with the dungeon's events listed, not with a route.
- **Addon v0.10.3: line graph (user request).** The overview graph is now a line over the last 2 hours of
  played time (`Metrics:PlayedWindow`; time between sessions is skipped and marked with a faint line). XP, kills
  and quests show what was gained in the window (`relative`); quests are drawn as steps at the exact times; gold
  shows the money held. Clock times along the bottom, and hovering shows the time and value of the nearest point.
  Graph defs now provide `series(since)` instead of hourly values (`UI:LineGraph` replaces the bar graph).
- **Desktop v0.2.0: JSONL export/import and backups (spec F-011).**
  - `storage/jsonl.py` exports the whole database as JSON Lines: a header line (`format: "forever-chronicle"`,
    `format_version` 1, app version, DB schema), then one line per record with `record_type`. Character
    records are referenced by their natural key (GUID), never by the local UUID. Local-only columns (IDs,
    import bookkeeping, screenshot file paths) are not exported.
  - Import is a merge: idempotent, row by row, and invalid rows are reported with their line numbers. Unknown
    record types are skipped and counted. Merge rule per type (`RECORD_TYPES`): events are immutable; sessions,
    positions, professions, characters and counters take the more complete or newer version. It runs in one
    transaction, recorded in `import_runs` (`source_type` jsonl), with a DB backup first.
  - Backups: before migrations (as before), before every JSONL import, daily at app start, and on demand. The
    newest 5 are kept. The Import tab has a "Datensicherung" section: Exportieren, Export importieren,
    Jetzt sichern, Sicherungsordner öffnen.
  - Checked against a copy of the real database: 175 records round-trip; re-import changes nothing.
- **Desktop v0.2.1: restore a backup (user request).** "Wiederherstellen …" on the Import tab: choose a backup
  (newest first, with its time and kind), confirm, then all data is replaced (`Database.restore`, SQLite backup API
  into the live connection). The current state is backed up first ("vor Wiederherstellen"), and the chosen file
  is protected from the 5-copy rotation. Older backups are migrated afterwards. Backups from newer versions and
  files that are not Journey Forever databases are refused. Backup file names are unique (counter when two
  are made in the same second).
- **Desktop v0.3.0: friends' characters, phase 1 (see docs/Sharing_Design.md).**
  - New tab "Freunde": your name (free text), "Teilen …" (dialog: own characters, categories per character, and
    screenshots picked one by one with thumbnails, none pre-selected), import a friend's `.fcshare`, and the
    friend list with remove.
  - `storage/share.py`: a ZIP with `share.jsonl` (JSONL with `kind: share`, `share_id`, `sender`, `created_at`,
    categories) plus picked pictures scaled to 1600 px. Import: the newest file of a friend replaces everything
    they shared before (characters and categories no longer shared disappear). It never touches my own
    characters or another friend's, and ignores older files. ZIP member names are never used as paths; record
    types are restricted. Pictures are stored in `%APPDATA%\ForeverChronicle\friends\<share_id>\`, staged and
    swapped after the commit.
  - Migration 8: `owners`, `characters.owner_id`. Friends' characters are never exported again (JSONL backup
    or share), and backup imports cannot write to them. The screenshot matcher only handles my own
    characters.
  - Sidebar: "Meine Charaktere", then one group per friend; the app starts on my own character.
  - Next (phase 2): the in-game character layer around the whole addon window (user decision): default is the
    played character, with a choice of all characters of the account and all friends' characters, fed by
    `Friends\FriendsData.lua`, which the desktop app writes.
- **Phase 2 of sharing: friends in game (addon v0.11.0, desktop v0.4.0).**
  - Desktop finds the game through Battle.net (`wow/battlenet.py`): product.db (generic protobuf decoding),
    Battle.net.config, and the Windows uninstall entries; then the drive scan. `client_from_path` only checks the
    chosen folder.
  - Desktop writes `Interface\AddOns\ForeverChronicle\Friends\FriendsData.lua` (`wow/friends_data.py`) at
    start and after every friend import or removal. Friend characters use the addon's own record shape, trimmed
    (200 events, routes of the last 3 sessions, at most 60,000 points in total). It uses a strict literal-only
    serializer: plain ASCII, \ddd escapes, one function per character. The real-Lua test is
    `tests/addon/dump_friends.js`. The Freunde tab shows the in-game status.
  - Addon: `Core/View.lua` (FC:ViewChar/ViewStream/ViewSnapshot/MapInfo/InstanceName/StoredEntrance) and
    `UI/ViewBar.lua`, a character chooser under the title (scrollable list: played character, account alts,
    friends grouped by name). Every tab shows the chosen character, with the banner "nur lesen" and
    "Zurück zu mir". Live-only parts of the overview (model, gear, XP, gold, graph) only show for the played
    character. Recording always goes to the played character.
  - **Install rule changed:** mirror with `robocopy /MIR /XF FriendsData.lua`, place the placeholder only if
    missing, and compare hashes without that file (the desktop app owns it in the game folder).
  - Tests: desktop `test_battlenet`, `test_friends_data` (writes `tests/fixtures/FriendsData.lua`); addon
    phase 12 loads that fixture.
- **Split for CurseForge (addon v0.14.0).** `addons/ForeverChronicle` is the standalone public addon.
  `addons/ForeverChronicle_Share` is the private companion for the friend group (Share module, `Friends.lua` view
  source, `Friends/FriendsData.lua`, its strings, `## Dependencies: ForeverChronicle`), distributed only through
  the cloud folder.
  - Main addon extension points: `FC:RegisterViewSource{ entries, data(kind), emptyNoteKey }` (characters for the
    chooser), and modules from later-loading addons get their default settings in `FC:NewModule`.
  - Player-visible texts no longer mention the desktop app.
  - `tools/package_curseforge.py` checks the main addon (file types, .toc and files in sync, no links, donation
    or ad words, no references to desktop, cloud or companion in visible texts; code without companion data or
    runtime code loading), then builds `dist/curseforge/ForeverChronicle/` and `ForeverChronicle-<version>.zip`.
  - The sync script writes `ForeverChronicle_Share/Friends/FriendsData.lua`. The test runner loads the
    companion after the main addon's ADDON_LOADED (like the game); phase 14 runs the main addon alone.
  - Install rule: the main addon is mirrored completely; in the companion, keep `Friends\FriendsData.lua`.
  - Incident: installing removed the old `ForeverChronicle\Friends\FriendsData.lua` in the game folder, which held
    the friend "Gigel" (character Zitter) imported with the old desktop share. It was regenerated from the desktop
    database (writer from commit 6a79977, read-only) into the companion folder. The cloud sync replaces it as soon
    as it runs, so Gigel needs the cloud setup.
- **Cloud sync, in-game first (user decision; docs/Sharing_Design.md version 2).**
  - Addon v0.13.0: the data-only addon `ForeverChronicle_Share` plus `Modules/Share.lua` (written on logout and
    /reload) and the settings section "Mit Freunden teilen" (name, characters, categories; default everything on).
  - `sync/ForeverSync.ps1` (PowerShell only), `ForeverSync.vbs` (hidden start from the Startup folder; no admin
    rights needed) and `Einrichten.bat` (lives in `<cloud>/tools`; setup from there). Each run: self-update,
    addon update from `<cloud>/addon` (WoW closed), upload of `ForeverChronicle_Share.lua` to `<cloud>/players`,
    download with a strict plain-data check (one linear regex), then `Friends/FriendsData.lua` with each friend
    loaded on its own in an empty environment, a daily backup (10 days), and `sync.log`. Settings live in
    `%LOCALAPPDATA%/ForeverChronicle/sync`.
  - `tools/publish_to_cloud.py` copies the addons and the sync files into the cloud folder; every PC installs them.
  - The desktop share feature is removed (Freunde tab, share dialog, `.fcshare` files, the desktop
    FriendsData writer). The `owners` table and `characters.owner_id` stay (migration 8). `test_sync.py` now writes
    `tests/fixtures/FriendsData.lua` from the script's real output, and addon phase 12 loads it.
  - To start: create a shared cloud folder, run `tools/publish_to_cloud.py <folder>`, then on every PC
    `<folder>/tools/Einrichten.bat`.
  - Tests: `desktop/tests/test_sync.py` runs the real script against temporary folders.
- **Addon v0.12.0: gear for other characters (user request).** The `Modules/Gear.lua` snapshot `snapshots.gear` (slot,
  slotName, link, item, icon, quality) is taken at login and on `PLAYER_EQUIPMENT_CHANGED`. The overview shows alts'
  and friends' gear slots from it (icon, quality border, tooltip via `SetHyperlink`); only the 3D model stays for
  the played character. Desktop: migration 9 `gear`, import, JSONL type `gear`, share category "Ausrüstung", the
  friends file (`snapshots.gear`) and an "Ausrüstung" list on the overview. Next (open): test whether
  `SetCustomRace` / dressing a model (`TryOn`) work in Forever, for a dressed model of other characters.
  The addon test runner now writes `tests/fixtures/ForeverChronicle.lua` right after phase 3. When the shared data
  changes, run npm test, pytest, then npm test again (phase 12 needs the friends file that pytest writes).
- **Package for friends (user request).** `tools/package_for_friend.py` builds `dist/ForeverChronicle-<version>.zip`
  (about 28 MB; too big for Discord's free 10 MB limit, so share it via OneDrive, Google Drive or similar). It
  contains the addon, the desktop app source, `Journey Forever starten.bat`, `LIES MICH.txt` and the 52 map images
  in `desktop/forever_chronicle/maps/` (in git since 2026-10-15, about 29 MB; `map_art` uses the user's own
  images in `%APPDATA%\ForeverChronicle\maps` first, then the bundled ones).
  - The batch finds Python 3.11+ (py launcher, PATH or the per-user install folder), offers
    `winget install Python.Python.3.12 --scope user`, and creates the venv in `%LOCALAPPDATA%\ForeverChronicle\venv`
    (short path; a deep unzip folder hit the 260-character limit). It installs `PySide6-Essentials` once (the
    app only uses QtCore, QtGui and QtWidgets), runs `python -m forever_chronicle.setup_addon` (finds the game via
    the settings, Battle.net or the drive scan; asks for the folder otherwise; mirrors the addon and keeps
    `Friends\FriendsData.lua`), then starts the app. `FC_SETUP_ONLY=1` skips the start (for testing).
  - Not yet tested end to end on a clean PC (Python install and pip download). The Python parts are covered by
    `tests/test_package.py`.
- **Desktop:** the icon overhaul was reverted at the user's request; text UI stays.
  - Shows the full name. Kill/XP counters are imported (`character_stats`, migration 4) and replace "Stufenaufstiege".
  - Open question for the user: real WoW icons for the desktop. Options: export from the local client with
    wow.export, or the Wowhead icon CDN.
- **Desktop** (`desktop/`, start with `desktop/Journey Forever.bat`). Tabs: Übersicht, Chronik, Karte,
  Berufe, Screenshots, Import, Diagnose.
  - The Karte tab shows your map art with the route, event markers, a time slider, play/pause and 1×/2×/4×/10× speeds
    (1× = 1 min of play per second), session filter, continent view, follow map, and an instance notice.
    Selecting an event in the Chronik moves the map there.
  - Map art: the user's 52 explored-zone maps were imported into `%APPDATA%\ForeverChronicle\maps\<uiMapID>.jpg`.
    The Import tab has "Kartenbilder importieren …". Coordinates were verified against real probe data
    (Orgrimmar/Cleft of Shadow, Kalimdor rectangle).
- Tests: `tests/addon` (`npm test`: 14 queue tests and 13 phases) and `desktop` (`pytest`, 93 tests). All pass.
- In-game confirmed by the user: window, import, Screenshots tab (v0.2.0). Not yet seen in game: v0.2.1 and v0.3.0 changes.
