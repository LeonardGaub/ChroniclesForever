-- Journey Forever - Route
-- Reads the compact "positions" stream into points (cached, updated incrementally) and provides the route
-- rules shared with the desktop app (spec F-005):
--   * coordinates are never interpolated; lines only connect consecutive recorded points (the in-game map
--     draws them as curves through those points when zoomed in, Route.CurvePoint; nothing stored changes)
--   * a time gap, a map change, a taxi change, a teleport or an instance point ends a segment
--   * a time lookup returns the point covering that time, else the nearest recorded point
--   * old points are thinned out, never moved: when the positions stream reaches its cap, the oldest
--     points lose the samples that lie on a nearly straight line and go to the "routeArchive" stream
--
-- Point: { time, endTime, mapID, x, y, taxi, jump, mounted, cause, instanceID }
--   taxi, jump, mounted: true or not there at all (a route has hundreds of thousands of points; see Route.Parse)
--   cause: "H" (hearthstone) or "P" (another teleport spell) on the first point after a teleport the player cast
--
-- A long route must not be walked through again for every new point: the points are read once and continued
-- (Route.Points), and so is what the map page asks about all of them (the index below, Route.ViewSegments).

local ADDON, FC = ...
local Util = FC.Util

local Route = {}
FC.Route = Route

Route.GAP_SECONDS = 120

-------------------------------------------------------------------------------
-- Parsing and cache
-------------------------------------------------------------------------------

-- "time,mapID,x,y,until,flags,instanceID" -> point, or false if malformed.
function Route.Parse(text)
  if type(text) ~= "string" then return false end
  local t, map, x, y, untilT, flags, inst = text:match("^(%d+),(%d*),([%d%.]*),([%d%.]*),(%d*),(%a*),(%d*)$")
  if not t then return false end
  t, x, y = tonumber(t), tonumber(x), tonumber(y)
  local mapID, instanceID = tonumber(map), tonumber(inst)
  if (x == nil) ~= (y == nil) or (not mapID and not instanceID) then return false end
  -- Five fields for a plain point; marks only where a point has them. That halves a point's memory.
  local p = { time = t, endTime = tonumber(untilT) or t, mapID = mapID, x = x, y = y }
  if instanceID then p.instanceID = instanceID end
  if flags ~= "" then
    if flags:find("T", 1, true) then p.taxi = true end
    if flags:find("J", 1, true) then p.jump = true end
    if flags:find("M", 1, true) then p.mounted = true end
    p.cause = flags:match("[HP]")
  end
  return p
end

-- Archive records hold many points each: "point;point;..." (one string per chunk keeps the saved file small).
Route.ARCHIVE_CHUNK = 400

local function archivePoints(stream, out)
  for _, chunk in ipairs(stream.records) do
    if type(chunk) == "string" then
      for text in chunk:gmatch("[^;]+") do
        local p = Route.Parse(text)
        if p then out[#out + 1] = p end
      end
    end
  end
end

-------------------------------------------------------------------------------
-- Index: what the map page asks about the whole route (the maps visited, the stretches on one map, the times
-- with points, the dungeons walked into), kept up while the points are read. It covers the points that can no
-- longer change: all but the newest record's, which is read again every time (a stationary point is extended).
-- Whoever reads the index adds those last points (Route.Stable tells how many came before them).
-------------------------------------------------------------------------------

Route.ENTRY_SECONDS = 60
Route.TIMELINE_GAP = 300 -- a break longer than this (no points) is collapsed on the timeline

-- True when the instance point p follows the outdoor point prev closely enough for prev to be the entrance.
local function entered(prev, p)
  return p.instanceID and prev and not prev.instanceID and prev.mapID and prev.x and not prev.taxi
    and p.time - prev.endTime <= Route.ENTRY_SECONDS
end

local function newIndex()
  return { count = 0, maxEnd = 0, zones = {}, zoneSeen = {}, runs = {}, intervals = {}, entrances = {} }
end

-- Takes the points up to index upTo into the index.
--   zones:     map IDs in the order they were first visited
--   runs:      { mapID, instanceID, first, last }: point indexes of a stretch on one map (or in one dungeon)
--   intervals: { from, to, offset }: times with points, as Route.Timeline counts them over the whole route
--   entrances: instanceID -> { mapID, x, y }, as Route.DerivedEntrances finds them
local function indexPoints(index, points, upTo)
  if upTo <= index.count then return end
  local zones, seen, runs, intervals, entrances = index.zones, index.zoneSeen, index.runs, index.intervals,
    index.entrances
  local run, interval, maxEnd = runs[#runs], intervals[#intervals], index.maxEnd
  local prev = points[index.count]
  local gap = Route.TIMELINE_GAP
  for i = index.count + 1, upTo do
    local p = points[i]
    local mapID, instanceID, endTime = p.mapID, p.instanceID, p.endTime
    if mapID and not seen[mapID] then
      seen[mapID] = true
      zones[#zones + 1] = mapID
    end
    if run and run.mapID == mapID and run.instanceID == instanceID then
      run.last = i
    else
      run = { mapID = mapID, instanceID = instanceID, first = i, last = i }
      runs[#runs + 1] = run
    end
    if interval and p.time - interval.to <= gap then
      if endTime > interval.to then interval.to = endTime end
    else
      interval = { from = p.time, to = endTime,
        offset = interval and interval.offset + (interval.to - interval.from) or 0 }
      intervals[#intervals + 1] = interval
    end
    if endTime > maxEnd then maxEnd = endTime end
    if instanceID and entered(prev, p) then
      entrances[instanceID] = { mapID = prev.mapID, x = prev.x, y = prev.y }
    end
    prev = p
  end
  index.count, index.maxEnd = upTo, maxEnd
end

local cache = { key = nil, version = nil }

-- The index of a list of points, if it is the list Route.Points returns (other lists have none).
local function indexOf(points)
  return points == cache.out and cache.index or nil
end

-- How many points of a list, counted from its start, can no longer change: all of them, except for the list
-- Route.Points returns, whose last point is read again with every call.
function Route.Stable(points)
  local index = indexOf(points)
  return index and index.count or #points
end

-- The latest time any point of a list lasts to (normally its last point's).
function Route.EndTime(points)
  local index, latest, from = indexOf(points), 0, 1
  if index then latest, from = index.maxEnd, index.count + 1 end
  for i = from, #points do
    if points[i].endTime > latest then latest = points[i].endTime end
  end
  return latest
end

-- All points of the viewed character (FC:ViewChar) in time order: the archive, then the positions stream.
-- Only new records are parsed and appended; the newest record is always re-read because a stationary point
-- may have been extended. The returned list is reused (and grows) while the character stays the same.
function Route.Points()
  local stream = FC:ViewStream("positions")
  local archive = FC:ViewStream("routeArchive")
  local key = FC:ViewKey()
  local records = stream.records
  local n = #records
  local first = (stream.nextSeq or n + 1) - n
  local archiveVersion = tostring(archive.nextSeq) .. "/" .. #archive.records
  local version = tostring(key) .. ":" .. archiveVersion .. ":" .. tostring(stream.nextSeq) .. ":" .. tostring(records[n])
  if cache.key == key and cache.version == version and cache.out then
    return cache.out, version -- unchanged: no parsing, no new tables
  end

  if cache.key ~= key or first ~= cache.firstSeq or cache.archiveVersion ~= archiveVersion or not cache.out
      or n < cache.parsed then
    -- New character, or records moved to the archive: start over.
    cache.key, cache.firstSeq, cache.archiveVersion = key, first, archiveVersion
    cache.out, cache.parsed, cache.index = {}, 0, newIndex()
    archivePoints(archive, cache.out)
    cache.base = #cache.out
  end

  -- cache.base: number of points before the newest parsed record (which may have changed since).
  local out = cache.out
  for i = #out, cache.base + 1, -1 do out[i] = nil end
  for i = math.max(1, cache.parsed), n do
    if i == n then cache.base = #out end
    local p = Route.Parse(records[i])
    if p then out[#out + 1] = p end
  end
  cache.parsed = n
  cache.version = version
  indexPoints(cache.index, out, cache.base)
  return out, version
end

-------------------------------------------------------------------------------
-- Geometry
-------------------------------------------------------------------------------

-- How the points of a map lie on the view map: kind, then the numbers to place them with.
--   1  the view map itself
--   2  a zone on its continent (the view): x' = left + x * width
--   3  a continent whose zone is the view: x' = (x - left) / width, shown only inside the zone
--   0  not on the view map
local function placement(mapID, view)
  if mapID == view then return 1 end
  local info = FC:MapInfo(mapID)
  if info and info.continent == view and info.minX then
    return 2, info.minX, info.maxX - info.minX, info.minY, info.maxY - info.minY
  end
  local zone = FC:MapInfo(view)
  if zone and zone.continent == mapID and zone.minX and zone.maxX > zone.minX and zone.maxY > zone.minY then
    return 3, zone.minX, zone.maxX - zone.minX, zone.minY, zone.maxY - zone.minY
  end
  return 0
end

local function place(kind, left, width, top, height, x, y)
  if kind == 1 then return x, y end
  if kind == 2 then return left + x * width, top + y * height end
  if kind == 3 then
    x, y = (x - left) / width, (y - top) / height
    if x >= 0 and x <= 1 and y >= 0 and y <= 1 then return x, y end
  end
  return nil
end

-- Normalized position of a point on the view map, or nil if it is not on that map.
-- Zone points can be shown on their continent, and continent points on a zone that contains them.
function Route.Project(p, view)
  if not p.mapID or not p.x then return nil end
  if p.mapID == view then return p.x, p.y end
  local kind, left, width, top, height = placement(p.mapID, view)
  return place(kind, left, width, top, height, p.x, p.y)
end

-- Map geometry was recorded or changed (Modules/Positions.lua): route lines kept for a map are built again.
local mapsVersion = 0
function Route.MapsChanged()
  mapsVersion = mapsVersion + 1
end

-------------------------------------------------------------------------------
-- Dungeon entrances: the client gives no position inside instances, so instance moments are shown at the
-- entrance. Recorded entrances (FC.db.entrances: encounter journal or where the player walked in, see
-- Modules/Positions.lua) come first; otherwise the entrance is derived from the route.
-------------------------------------------------------------------------------

-- instanceID -> { mapID, x, y }: the last outdoor point shortly before each entry into an instance.
local derived = { version = nil, list = {} }
function Route.DerivedEntrances(points, version)
  if version and derived.version == version then return derived.list end
  local list, from = {}, 1
  local index = indexOf(points)
  if index then -- known for all but the last points
    for id, entrance in pairs(index.entrances) do list[id] = entrance end
    from = index.count + 1
  end
  local prev = points[from - 1]
  for i = from, #points do
    local p = points[i]
    if entered(prev, p) then list[p.instanceID] = { mapID = prev.mapID, x = prev.x, y = prev.y } end
    prev = p
  end
  derived.version, derived.list = version, list
  return list
end

function Route.Entrance(instanceID)
  if not instanceID then return nil end
  local stored = FC:StoredEntrance(instanceID)
  if stored then return stored end
  local points, version = Route.Points()
  return Route.DerivedEntrances(points, version)[instanceID]
end

-- Where something is shown on the map: its own position, or for instance points the dungeon entrance
-- (entrance = true). nil when neither is known.
function Route.Locate(p)
  if not p then return nil end
  if p.mapID and p.x then return p end
  if p.instanceID then
    local e = Route.Entrance(p.instanceID)
    if e then return { mapID = e.mapID, x = e.x, y = e.y, entrance = true, instanceID = p.instanceID } end
  end
  return nil
end

-- The map to show for a point: its zone. The client sometimes reports only the continent (between zones,
-- on boats and zeppelins); then the smallest known zone containing the point is used, else the continent.
-- Instance points use the zone of their dungeon entrance.
function Route.ZoneFor(p)
  if p and not p.mapID and p.instanceID then p = Route.Locate(p) end
  if not p or not p.mapID then return nil end
  if not p.x then return p.mapID end
  local best, bestArea
  FC:EachMap(function(id, info)
    if id ~= p.mapID and info.continent == p.mapID and info.minX then
      local area = (info.maxX - info.minX) * (info.maxY - info.minY)
      if p.x >= info.minX and p.x <= info.maxX and p.y >= info.minY and p.y <= info.maxY
          and (not bestArea or area < bestArea) then
        best, bestArea = id, area
      end
    end
  end)
  return best or p.mapID
end

-- Zone maps that have points, followed by the continents that contain them.
function Route.Views(points)
  local zones, continents, seen = {}, {}, {}
  local from = 1
  local index = indexOf(points)
  if index then -- known for all but the last points
    for i, z in ipairs(index.zones) do zones[i], seen[z] = z, true end
    from = index.count + 1
  end
  for i = from, #points do
    local p = points[i]
    if p.mapID and not seen[p.mapID] then
      seen[p.mapID] = true
      zones[#zones + 1] = p.mapID
    end
  end
  for _, z in ipairs(zones) do
    local info = FC:MapInfo(z)
    local c = info and info.minX and info.continent
    if c and not seen[c] then
      seen[c] = true
      continents[#continents + 1] = c
    end
  end
  for _, c in ipairs(continents) do zones[#zones + 1] = c end
  return zones
end

-- Teleports (hearthstone, portals) must not draw a line across the map. The addon flags the first point
-- after a loading screen ("J"). Teleports without one, and routes recorded before the flag, are recognised
-- by a step faster than any mount or flight path. Speeds are measured on the continent so cities and zones
-- compare alike: recorded ground travel and flight paths peak around 0.0015 continent widths per second.
Route.TELEPORT_SPEED = 0.004       -- continent widths per second
Route.TELEPORT_DISTANCE = 0.01     -- shorter steps never count as a teleport
Route.UNKNOWN_ZONE_SCALE = 0.1     -- assumed size of a zone without continent geometry (new Forever zones)

-- Size of one map unit in continent widths: 1 on a continent, the zone's width on it, else the assumption.
local function continentScale(mapID)
  local info = FC:MapInfo(mapID)
  if info and info.mapType == Util.MapType.Continent then return 1 end
  if info and info.minX and info.maxX > info.minX then return info.maxX - info.minX end
  return Route.UNKNOWN_ZONE_SCALE
end

-- True when the step from prev to p (both on the same map) is a teleport.
-- scales (optional): a table the caller keeps, so each map's size is looked up only once (mapID -> scale).
function Route.IsJump(prev, p, scales)
  if p.jump then return true end
  if prev.taxi or p.taxi or not (prev.x and p.x) then return false end
  local scale = scales and scales[p.mapID]
  if not scale then
    scale = continentScale(p.mapID)
    if scales and p.mapID then scales[p.mapID] = scale end
  end
  local d = math.sqrt((p.x - prev.x) ^ 2 + (p.y - prev.y) ^ 2) * scale
  return d >= Route.TELEPORT_DISTANCE and d / math.max(1, p.time - prev.endTime) > Route.TELEPORT_SPEED
end

-- True when a route line connects prev to p (same map, no time gap, same travel mode, no teleport).
function Route.Connected(prev, p, scales)
  return p.time - prev.endTime <= Route.GAP_SECONDS and prev.mapID == p.mapID and prev.taxi == p.taxi
    and not Route.IsJump(prev, p, scales)
end

-------------------------------------------------------------------------------
-- Thinning old points (archive)
-------------------------------------------------------------------------------

Route.THIN_TOLERANCE = 0.0005   -- map units a dropped sample may lie off the remaining line
Route.THIN_MAX_SECONDS = 90     -- kept points stay closer than this, so lines never break at GAP_SECONDS
Route.THIN_DWELL = 10           -- a sample where the player stood this long is always kept

-- Where a replay shows the player at time t between the connected points a and b (see Route.Glide).
local function glideAt(a, b, t)
  if t <= a.endTime or b.time <= a.endTime then return a.x, a.y end
  local f = math.min(1, (t - a.endTime) / (b.time - a.endTime))
  return a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f
end

-- How far a replay over a -> b would be from the sample p, at the start and the end of p's time.
local function offLine(a, b, p)
  local worst = 0
  for _, t in ipairs({ p.time, p.endTime }) do
    local x, y = glideAt(a, b, t)
    worst = math.max(worst, math.sqrt((x - p.x) ^ 2 + (y - p.y) ^ 2))
  end
  return worst
end

-- Removes samples that a replay would show at nearly the same place anyway: on a straight line between their
-- neighbours, passed at an even pace. Kept records are returned unchanged (same strings, never moved);
-- line ends, dwell points, teleports and instance points are kept.
-- "anchor" is the last kept sample; "skipped" are the dropped samples since then, all close to the line from
-- the anchor to the current sample.
function Route.Thin(records)
  local kept, pts = {}, {}
  for _, text in ipairs(records) do
    local p = Route.Parse(text)
    if p then pts[#pts + 1] = { p = p, text = text } end
  end
  local anchor, skipped = nil, {}
  local function keep(item)
    kept[#kept + 1] = item.text
    anchor, skipped = item, {}
  end
  for i, item in ipairs(pts) do
    local p, prev = item.p, pts[i - 1]
    if not anchor or not p.x or not prev.p.x or not Route.Connected(prev.p, p)
        or p.endTime - p.time >= Route.THIN_DWELL or p.mounted ~= prev.p.mounted then
      if prev and prev ~= anchor then keep(prev) end
      keep(item)
    elseif prev ~= anchor then
      -- Can prev be dropped? The line from the last kept sample to p must pass close to all in between.
      local a = anchor.p
      local ok = p.time - a.endTime <= Route.THIN_MAX_SECONDS
      if ok then
        skipped[#skipped + 1] = prev
        for _, s in ipairs(skipped) do
          if offLine(a, p, s.p) > Route.THIN_TOLERANCE then ok = false; break end
        end
      end
      if not ok then keep(prev) end
    end
  end
  local last = pts[#pts]
  if last and last ~= anchor then kept[#kept + 1] = last.text end
  return kept
end

-------------------------------------------------------------------------------
-- Segments
-------------------------------------------------------------------------------

-- Index of the last point with time <= t (0 if none).
local function lastAtOrBefore(points, t) return Util.BinarySearch(points, t, "time") end

-- Segments are built point by point. The builder keeps the line that is still open and what it found out about
-- each map (how its points lie on the view map, its size), so a list of segments can be continued where it
-- ended instead of being built again.
local function newBuilder(view)
  return { view = view, segments = {}, places = {}, scales = {} }
end

-- { kind, left, width, top, height } for a map's points on the builder's view map (see placement).
local function placeOf(builder, mapID)
  local known = builder.places[mapID]
  if not known then
    known = { placement(mapID, builder.view) }
    builder.places[mapID] = known
  end
  return known
end

local function addPoint(builder, p)
  local x, y
  if p.mapID and p.x then
    local at = placeOf(builder, p.mapID)
    x, y = place(at[1], at[2], at[3], at[4], at[5], p.x, p.y)
  end
  if not x then
    builder.current, builder.prev = nil, p
    return
  end
  local current, prev = builder.current, builder.prev
  if not current or not prev or not Route.Connected(prev, p, builder.scales) then
    current = { taxi = p.taxi, points = {}, first = p }
    builder.segments[#builder.segments + 1] = current
    builder.current = current
  end
  current.points[#current.points + 1] = { x, y, p.time }
  builder.prev = p
end

-- Segments on the view map within [startTime, endTime]:
-- list of { taxi, points = { {x, y, time}, ... }, first = the point the segment starts with }.
-- last (optional): only the points up to this index. With a start time, the points long before it are skipped
-- without being looked at (the list is in time order).
function Route.Segments(points, view, startTime, endTime, last)
  local builder = newBuilder(view)
  local first = 1
  last = last or #points
  if startTime then first = math.max(1, lastAtOrBefore(points, startTime) - 1) end
  for i = first, last do
    local p = points[i]
    if endTime and p.time > endTime then break end
    if startTime and p.endTime < startTime then
      builder.current, builder.prev = nil, nil
    else
      addPoint(builder, p)
    end
  end
  return builder.segments
end

-- The segments of all points that can no longer change (Route.Stable) on the view map, over the whole time.
-- For the list Route.Points returns they are kept and only continued with the points that came since the last
-- call, and stretches on other maps are passed over without looking at their points. The list returned is the
-- kept one: it grows with the next call for the same map and is given up when another map is asked for.
local viewLines = {}
function Route.ViewSegments(points, view)
  local index = indexOf(points)
  if not index then return Route.Segments(points, view) end
  local kept = viewLines
  if kept.points ~= points or kept.view ~= view or kept.maps ~= mapsVersion then
    kept.points, kept.view, kept.maps = points, view, mapsVersion
    kept.builder, kept.run, kept.next = newBuilder(view), 1, 1
  end
  local builder, runs = kept.builder, index.runs
  local r = kept.run
  while runs[r] do
    local run = runs[r]
    local from, to = math.max(run.first, kept.next), run.last
    if from <= to then
      if not run.mapID or placeOf(builder, run.mapID)[1] == 0 then
        builder.current, builder.prev = nil, points[to] -- not on this map: as if every point had been tried
      else
        for i = from, to do addPoint(builder, points[i]) end
      end
      kept.next = to + 1
    end
    if not runs[r + 1] then break end -- stay on the last stretch: it may grow
    r = r + 1
  end
  kept.run = r
  return builder.segments
end

-------------------------------------------------------------------------------
-- Time lookup
-------------------------------------------------------------------------------

-- How far the time t is from a point's time (0 while the point lasts).
local function timeFrom(p, t)
  return math.min(math.abs(t - p.time), math.abs(t - p.endTime))
end

function Route.PointAt(points, t)
  if #points == 0 then return nil end
  local i = lastAtOrBefore(points, t)
  local before, after = points[i], points[i + 1]
  if before and before.time <= t and t <= before.endTime then return before end
  if before and after then return timeFrom(after, t) < timeFrom(before, t) and after or before end
  return before or after
end

-- Where a replay shows the player at time t: like PointAt, but between two points joined by a route line the
-- marker moves along that line instead of jumping from sample to sample. The line itself only connects
-- recorded points, so the marker never leaves the drawn route (and thinned stretches replay as before).
-- curve: { before, a, b, after, f } for a map that draws the line as a curve (Route.CurvePoint): the line's
-- points, their connected neighbours (nil where the line starts or ends) and how far along it the marker is.
function Route.Glide(points, t)
  local i = lastAtOrBefore(points, t)
  local a, b = points[i], points[i + 1]
  if a and b and a.x and b.x and t > a.endTime and t < b.time and Route.Connected(a, b) then
    local x, y = glideAt(a, b, t)
    local before, after = points[i - 1], points[i + 2]
    local curve = {
      before = before and before.x and Route.Connected(before, a) and before or nil, a = a, b = b,
      after = after and after.x and Route.Connected(b, after) and after or nil,
      f = b.time > a.endTime and math.min(1, (t - a.endTime) / (b.time - a.endTime)) or 0,
    }
    return { time = t, endTime = t, mapID = a.mapID, x = x, y = y, taxi = a.taxi, curve = curve }
  end
  return Route.PointAt(points, t)
end

-- The point at f (0 to 1) on the curve from (x1, y1) to (x2, y2) that passes through every route point: a
-- centripetal Catmull-Rom spline, which makes no loops or overshoots where a short line meets a long one.
-- (x0, y0) and (x3, y3) are the neighbouring points; pass the line's own end for a missing neighbour. Only for
-- drawing: the map draws a line as a few short pieces along it and the replay marker follows the same curve.
local EPSILON = 1e-9

function Route.CurvePoint(x0, y0, x1, y1, x2, y2, x3, y3, f)
  local d12 = math.sqrt((x2 - x1) ^ 2 + (y2 - y1) ^ 2)
  if d12 < EPSILON then return x1, y1 end
  local d01 = math.sqrt((x1 - x0) ^ 2 + (y1 - y0) ^ 2)
  local d23 = math.sqrt((x3 - x2) ^ 2 + (y3 - y2) ^ 2)
  -- A missing neighbour (or one on the same spot): the line's other end, mirrored.
  if d01 < EPSILON then x0, y0, d01 = 2 * x1 - x2, 2 * y1 - y2, d12 end
  if d23 < EPSILON then x3, y3, d23 = 2 * x2 - x1, 2 * y2 - y1, d12 end
  local t01, t12, t23 = math.sqrt(d01), math.sqrt(d12), math.sqrt(d23)
  -- Tangents at both ends, then the cubic Hermite curve between them.
  local m1x = (x2 - x1) + t12 * ((x1 - x0) / t01 - (x2 - x0) / (t01 + t12))
  local m1y = (y2 - y1) + t12 * ((y1 - y0) / t01 - (y2 - y0) / (t01 + t12))
  local m2x = (x2 - x1) + t12 * ((x3 - x2) / t23 - (x3 - x1) / (t12 + t23))
  local m2y = (y2 - y1) + t12 * ((y3 - y2) / t23 - (y3 - y1) / (t12 + t23))
  local f2, f3 = f * f, f * f * f
  local h1, h2, h3, h4 = 2 * f3 - 3 * f2 + 1, f3 - 2 * f2 + f, -2 * f3 + 3 * f2, f3 - f2
  return h1 * x1 + h2 * m1x + h3 * x2 + h4 * m2x, h1 * y1 + h2 * m1y + h3 * y2 + h4 * m2y
end

-------------------------------------------------------------------------------
-- Timeline: the slider shows only time with route points. Logouts and longer breaks are collapsed, so a
-- slider over many sessions is not mostly empty. Value = seconds of active time since the start.
-------------------------------------------------------------------------------

-- The index covers a time range when the range holds every point whole: then nothing is cut off at its ends,
-- and what the index counted over all points is what the range would give.
local function coveredBy(index, points, startTime, endTime)
  if not index or index.count == 0 or startTime > points[1].time or endTime < index.maxEnd then return false end
  for i = index.count + 1, #points do
    if points[i].endTime > endTime then return false end
  end
  return true
end

-- { intervals = { { from, to, offset }, ... }, total } for the points within [startTime, endTime].
function Route.Timeline(points, startTime, endTime)
  local intervals, total, current = {}, 0, nil
  local first = math.max(1, lastAtOrBefore(points, startTime))
  local index = indexOf(points)
  if coveredBy(index, points, startTime, endTime) then
    -- The whole route: the intervals are known for all but the last points. Finished intervals are shared
    -- (they never change); the open one is copied, because the index goes on extending its own.
    local known = index.intervals
    for i = 1, #known - 1 do intervals[i] = known[i] end
    local open = known[#known]
    current = { from = open.from, to = open.to, offset = open.offset }
    intervals[#intervals + 1] = current
    total = current.offset
    first = index.count + 1
  end
  for i = first, #points do
    local p = points[i]
    if p and p.endTime >= startTime then
      if p.time > endTime then break end
      local from, to = math.max(p.time, startTime), math.min(p.endTime, endTime)
      if current and from - current.to <= Route.TIMELINE_GAP then
        current.to = math.max(current.to, to)
      else
        if current then total = total + (current.to - current.from) end
        current = { from = from, to = to, offset = total }
        intervals[#intervals + 1] = current
      end
    end
  end
  if current then total = total + (current.to - current.from) end
  if #intervals == 0 then
    intervals[1] = { from = startTime, to = endTime, offset = 0 }
    total = endTime - startTime
  end
  return { intervals = intervals, total = math.max(1, total) }
end

-- Index of the last interval starting at or before key (field "from" or "offset").
local function intervalAt(list, field, key)
  return list[math.max(1, Util.BinarySearch(list, key, field))]
end

function Route.TimeToValue(timeline, t)
  local iv = intervalAt(timeline.intervals, "from", t)
  return iv.offset + math.max(0, math.min(iv.to, t) - iv.from)
end

function Route.ValueToTime(timeline, v)
  local iv = intervalAt(timeline.intervals, "offset", v)
  return math.min(iv.to, iv.from + math.max(0, v - iv.offset))
end

-- Stretches of time in one zone (or dungeon) within [startTime, endTime], for the slider's colour bands:
-- list of { from, to, mapID, instanceID }. A stretch lasts until the next one starts.
function Route.ZoneRuns(points, startTime, endTime)
  local runs, current = {}, nil
  -- A stretch from `from` to `to` on a map or in a dungeon: goes on with the last one, or starts a new one.
  local function add(mapID, instanceID, from, to)
    if current and current.mapID == mapID and current.instanceID == instanceID then
      current.to = to
    else
      if current then current.to = math.max(current.to, from) end
      current = { from = from, to = to, mapID = mapID, instanceID = instanceID }
      runs[#runs + 1] = current
    end
  end
  local first = math.max(1, lastAtOrBefore(points, startTime))
  local index = indexOf(points)
  if coveredBy(index, points, startTime, endTime) then
    -- The whole route: the stretches are known for all but the last points.
    for _, run in ipairs(index.runs) do
      add(not run.instanceID and run.mapID or nil, run.instanceID, points[run.first].time, points[run.last].endTime)
    end
    first = index.count + 1
  end
  for i = first, #points do
    local p = points[i]
    if p.time > endTime then break end
    if p.endTime >= startTime then
      add(not p.instanceID and p.mapID or nil, p.instanceID, math.max(p.time, startTime),
        math.min(p.endTime, endTime))
    end
  end
  return runs
end

-- Sessions of the viewed character, newest first: list of { startedAt, endedAt }. The list is kept until a
-- session is added; only the newest one changes meanwhile (it is still running, or went on after a /reload).
local sessions = {}
function Route.Sessions()
  local stream = FC:ViewStream("sessions")
  local records = stream.records
  local n = #records
  local out = sessions.out
  if sessions.records ~= records or sessions.count ~= n or sessions.seq ~= stream.nextSeq then
    out = {}
    for i = n, 1, -1 do
      local s = records[i]
      out[#out + 1] = { startedAt = s.startedAt, endedAt = s.endedAt or time() }
    end
    sessions.records, sessions.count, sessions.seq, sessions.out = records, n, stream.nextSeq, out
  elseif n > 0 then
    out[1].startedAt, out[1].endedAt = records[n].startedAt, records[n].endedAt or time()
  end
  return out
end
