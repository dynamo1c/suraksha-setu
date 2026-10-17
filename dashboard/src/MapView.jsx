// The operations map: every live layer on a quiet CARTO Positron base map.
import { useEffect, useRef, useState } from 'react'
import { HoverCard, hoverInfo } from './Hover'
import { LngLatBounds, Map, Marker, NavigationControl, Popup, ScaleControl } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { C, GAUGE_COLORS, IMD_GRADES, LEVEL_COLORS, PERSON_COLORS, TREND_ARROW, fmtIST, shelterFill } from './api'
import { simplify } from './geo'

export const CHENNAI = [80.2, 13.0] // [lon, lat]

// A light, neutral raster canvas so the operational layers stand out. CARTO Positron was the
// first choice, but its tiles now return an "API KEY REQUIRED" watermark, so the default is Esri's
// World Light Gray Canvas (no key; labels as a separate layer drawn above our area fills).
// VITE_BASEMAP=osm switches to OpenStreetMap tiles rendered in grayscale.
const ESRI = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas'
const OSM_ATTR = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
const BASEMAPS = {
  esri: {
    sources: {
      base: { type: 'raster', tiles: [`${ESRI}/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}`], tileSize: 256, maxzoom: 16,
        attribution: `Esri, HERE, Garmin, ${OSM_ATTR}` },
      labels: { type: 'raster', tiles: [`${ESRI}/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}`], tileSize: 256, maxzoom: 16 },
    },
    base: { id: 'basemap', type: 'raster', source: 'base' },
  },
  osm: {
    sources: {
      base: { type: 'raster', tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], tileSize: 256, maxzoom: 19, attribution: OSM_ATTR },
    },
    base: { id: 'basemap', type: 'raster', source: 'base', paint: { 'raster-saturation': -1, 'raster-brightness-min': 0.35, 'raster-contrast': -0.15 } },
  },
}
const BASEMAP = BASEMAPS[import.meta.env.VITE_BASEMAP] || BASEMAPS.esri
const BASE_STYLE = { version: 8, sources: BASEMAP.sources, layers: [BASEMAP.base] }

const fc = (features) => ({ type: 'FeatureCollection', features })
const pt = (lon, lat, properties) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [lon, lat] }, properties })
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c])
const ringCentre = (ring) => {
  const n = ring.length - 1 || 1
  return [ring.slice(0, n).reduce((a, p) => a + p[0], 0) / n, ring.slice(0, n).reduce((a, p) => a + p[1], 0) / n]
}

// Each map source: which data it is built from, and how. A source is rebuilt and re-uploaded to
// MapLibre only when one of its inputs changed (the poller keeps unchanged responses as the same
// object), so a quiet 5 s poll costs nothing on the map.
const SOURCES = {
  cells: [(d) => [d.severity], (d) => {
    const half = (d.severity?.cell_deg || 0.1) / 2 // weather grid spacing differs per scenario
    return fc((d.severity?.cells || []).map((c) => ({
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [[
          [c.lon - half, c.lat - half], [c.lon + half, c.lat - half],
          [c.lon + half, c.lat + half], [c.lon - half, c.lat + half],
          [c.lon - half, c.lat - half],
        ]],
      },
      properties: { name: c.name, level: c.level, score: c.score, reasons: c.reasons.map(esc).join('<br>') },
    })))
  }],
  zone: [(d) => [d.emergency?.zone], (d) => fc(d.emergency?.zone ? [{ type: 'Feature', geometry: d.emergency.zone, properties: {} }] : [])],
  hazards: [(d) => [d.hazards], (d) => fc((d.hazards || []).map((h) => ({
    type: 'Feature', geometry: h.area, properties: { id: h.id, name: h.name || `Hazard ${h.id}`, severity: h.severity },
  })))],
  roads: [(d) => [d.roads], (d) => fc((d.roads || []).map((r) => ({
    type: 'Feature', geometry: r.area, properties: { id: r.id, status: r.status, source: r.source },
  })))],
  roadDots: [(d) => [d.roads], (d) => fc((d.roads || []).map((r) => pt(...ringCentre(r.area.coordinates[0]), { id: r.id, status: r.status })))],
  blockLines: [(d) => [d.roads], (d) => fc((d.roads || []).filter((r) => r.line).map((r) => ({
    type: 'Feature', geometry: r.line, properties: { id: r.id, status: r.status, name: r.road_name || '' },
  })))],
  routenet: [(d) => [d.routenet], (d) => (d.routenet?.features ? d.routenet : fc([]))],
  highlight: [(d) => [d.highlight], (d) => fc(d.highlight ? [{ type: 'Feature', geometry: d.highlight, properties: {} }] : [])],
  facilities: [(d) => [d.facilities], (d) => fc((d.facilities || []).filter((f) => !f.shelter_id).map((f) => pt(f.lon, f.lat, {
    id: f.id, kind: f.kind, designated: Boolean(f.designated),
    group: f.kind === 'hospital' || f.kind === 'clinic' ? 'health' : f.designated ? 'official' : f.kind === 'cyclone_shelter' ? 'shelter' : 'candidate',
  })))],
  risk: [(d) => [d.risk], (d) => fc((d.risk?.corridors || []).map((c) => ({
    type: 'Feature', geometry: c.line, properties: { id: c.id, level: c.level, blocked: Boolean(c.block_id) },
  })))],
  track: [(d) => [d.storm], (d) => {
    const track = d.storm?.points || []
    return fc(track.length > 1 ? [{ type: 'Feature', geometry: { type: 'LineString', coordinates: track.map((p) => [p.lon, p.lat]) }, properties: {} }] : [])
  }],
  trackPoints: [(d) => [d.storm], (d) => fc((d.storm?.points || []).map((p) => pt(p.lon, p.lat, { grade: p.grade, wind_kmh: p.wind_kmh ?? '', at: p.at })))],
  shelters: [(d) => [d.shelters], (d) => fc((d.shelters || []).map((s) => pt(s.lon, s.lat, {
    id: s.id, capacity: s.capacity,
    tone: s.status === 'closed' || shelterFill(s) >= 1 ? 'red' : shelterFill(s) > 0.8 ? 'amber' : 'blue',
  })))],
  sensors: [(d) => [d.sensors], (d) => fc((d.sensors || []).map((n) => pt(n.lon, n.lat, {
    id: n.id, name: n.name, water_cm: n.water_cm ?? '', threshold_cm: n.threshold_cm, road_status: n.road_status,
  })))],
  people: [(d) => [d.people], (d) => fc((d.people || []).map((p) => pt(p.lon, p.lat, {
    id: p.id, status: p.status, score: p.score, battery: p.battery ?? '', last: p.last_ping_at || '',
    reasons: p.reasons.map(esc).join('<br>'),
  })))],
  tasks: [(d) => [d.tasks], (d) => fc((d.tasks || []).map((t) => pt(t.lon, t.lat, { id: t.id, people: t.people.length, status: t.status })))],
}
const sameInputs = (a, b) => a && b && a.length === b.length && a.every((x, i) => x === b[i])

/** Where a selected item sits, for the highlight ring. */
function selectedPoint(sel, data) {
  if (!sel) return []
  const find = (list) => (list || []).find((x) => String(x.id) === String(sel.id))
  let at = null
  if (sel.layer === 'shelters' || sel.layer === 'tasks' || sel.layer === 'sensors') {
    const x = find({ shelters: data.shelters, tasks: data.tasks, sensors: data.sensors }[sel.layer])
    if (x) at = [x.lon, x.lat]
  } else if (sel.layer === 'roads') {
    const r = find(data.roads)
    if (r) at = ringCentre(r.area.coordinates[0])
  } else if (sel.layer === 'hazards') {
    const h = find(data.hazards)
    if (h) at = ringCentre(h.area.coordinates[0])
  } else if (sel.layer === 'facilities') {
    const f = sel.obj || find(data.facilities)
    if (f) at = [f.lon, f.lat]
  } else if (sel.layer === 'gauges') {
    const g = find(data.live?.gauges)
    if (g) at = [g.lon, g.lat]
  } else if (sel.layer === 'risk') {
    const c = find(data.risk?.corridors)
    if (c) at = c.line.coordinates[Math.floor(c.line.coordinates.length / 2)]
  }
  return at ? [pt(at[0], at[1], {})] : []
}

const levelColor = ['match', ['get', 'level'], ...Object.entries(LEVEL_COLORS).flat(), '#94A3B8']
const toneColor = ['match', ['get', 'tone'], 'red', C.red, 'amber', C.amber, C.blue]
const roadColor = ['match', ['get', 'status'], 'flooded', C.blue, 'risky', C.amber, C.ink]

function addLayers(map) {
  ;['cells', 'zone', 'hazards', 'roads', 'risk', 'route', 'track', 'trackPoints', 'shelters', 'sensors', 'people',
    'tasks', 'draft', 'roadDots', 'selected', 'blockLines', 'routenet', 'highlight', 'pick', 'facilities'].forEach((id) => map.addSource(id, { type: 'geojson', data: fc([]) }))
  // The routing graph's own roads (GraphHopper vector tiles via the API): what officials click to block.
  map.addSource('ghroads', {
    type: 'vector', tiles: [`${location.origin}/api/roads/tiles/{z}/{x}/{y}.mvt`], minzoom: 12, maxzoom: 16,
  })

  // LOW cells stay transparent: only cells with something to say are coloured.
  const notLow = ['!=', ['get', 'level'], 'LOW']
  map.addLayer({ id: 'cells', type: 'fill', source: 'cells', filter: notLow, paint: { 'fill-color': levelColor, 'fill-opacity': 0.2 } })
  map.addLayer({ id: 'cells-line', type: 'line', source: 'cells', filter: notLow, paint: { 'line-color': levelColor, 'line-opacity': 0.35, 'line-width': 0.5 } })

  map.addLayer({
    id: 'hazards', type: 'fill', source: 'hazards',
    paint: { 'fill-color': ['interpolate', ['linear'], ['get', 'severity'], 0.2, '#FCA5A5', 0.6, '#EF4444', 1, '#B91C1C'], 'fill-opacity': 0.3 },
  })
  map.addLayer({ id: 'hazards-line', type: 'line', source: 'hazards', paint: { 'line-color': '#B91C1C', 'line-width': 1.4, 'line-opacity': 0.8 } })
  map.addLayer({ id: 'zone', type: 'line', source: 'zone', paint: { 'line-color': C.red, 'line-width': 2, 'line-dasharray': [3, 2], 'line-opacity': 0.7 } })

  // Evacuation route network: every road people were told to walk, wider = more people on it.
  map.addLayer({
    id: 'routenet', type: 'line', source: 'routenet', layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: {
      'line-color': C.teal, 'line-opacity': 0.75,
      'line-width': ['interpolate', ['linear'], ['get', 'people'], 1, 1.5, 10, 4, 40, 9, 120, 14],
    },
  })
  map.addLayer({ id: 'roads', type: 'fill', source: 'roads', paint: { 'fill-color': roadColor, 'fill-opacity': 0.55 } })
  map.addLayer({
    id: 'gh-roads', type: 'line', source: 'ghroads', 'source-layer': 'roads', layout: { visibility: 'none', 'line-cap': 'round' },
    paint: { 'line-color': '#475569', 'line-opacity': 0.35, 'line-width': ['interpolate', ['linear'], ['zoom'], 12, 1.5, 16, 6] },
  })
  map.addLayer({
    id: 'gh-roads-hover', type: 'line', source: 'ghroads', 'source-layer': 'roads', filter: ['==', ['get', 'edge_id'], -1],
    layout: { visibility: 'none', 'line-cap': 'round' },
    paint: { 'line-color': C.blue, 'line-width': ['interpolate', ['linear'], ['zoom'], 12, 5, 16, 12], 'line-opacity': 0.6 },
  })
  map.addLayer({
    id: 'pick', type: 'line', source: 'pick', layout: { 'line-cap': 'round' },
    paint: { 'line-color': C.red, 'line-width': ['interpolate', ['linear'], ['zoom'], 12, 5, 16, 12], 'line-opacity': 0.85 },
  })
  map.addLayer({
    id: 'block-lines-casing', type: 'line', source: 'blockLines', layout: { 'line-cap': 'round' },
    paint: { 'line-color': '#fff', 'line-width': ['interpolate', ['linear'], ['zoom'], 11, 5, 16, 14] },
  })
  map.addLayer({
    id: 'block-lines', type: 'line', source: 'blockLines', layout: { 'line-cap': 'round' },
    paint: { 'line-color': roadColor, 'line-width': ['interpolate', ['linear'], ['zoom'], 11, 3, 16, 9], 'line-dasharray': [1.2, 0.8] },
  })
  map.addLayer({
    id: 'highlight', type: 'line', source: 'highlight', layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': C.violet, 'line-width': 5, 'line-opacity': 0.9 },
  })
  // Place names stay readable on top of the shaded zones, but under every line and marker.
  if (map.getSource('labels')) map.addLayer({ id: 'basemap-labels', type: 'raster', source: 'labels', paint: { 'raster-opacity': 0.9 } })

  const riskWidth = ['interpolate', ['linear'], ['zoom'], 10, 3, 15, 8]
  map.addLayer({
    id: 'risk-casing', type: 'line', source: 'risk', layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': '#fff', 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 5, 15, 12] },
  })
  map.addLayer({
    id: 'risk', type: 'line', source: 'risk', filter: ['!', ['get', 'blocked']],
    layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': levelColor, 'line-width': riskWidth },
  })
  map.addLayer({
    id: 'risk-blocked', type: 'line', source: 'risk', filter: ['get', 'blocked'],
    paint: { 'line-color': levelColor, 'line-width': riskWidth, 'line-dasharray': [1, 1] },
  })

  map.addLayer({
    id: 'road-dots', type: 'circle', source: 'roadDots', maxzoom: 14,
    paint: { 'circle-radius': 4.5, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5, 'circle-color': roadColor },
  })

  // Test-route lines: car under foot so both stay visible where they overlap.
  map.addLayer({
    id: 'route-casing', type: 'line', source: 'route', layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': '#fff', 'line-width': 8 },
  })
  map.addLayer({
    id: 'route-car', type: 'line', source: 'route', filter: ['==', ['get', 'profile'], 'car'],
    layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.violet, 'line-width': 5, 'line-opacity': 0.85 },
  })
  map.addLayer({
    id: 'route-foot', type: 'line', source: 'route', filter: ['==', ['get', 'profile'], 'foot'],
    layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': C.teal, 'line-width': 3.5, 'line-dasharray': [1.5, 1] },
  })

  map.addLayer({ id: 'track', type: 'line', source: 'track', paint: { 'line-color': C.violet, 'line-width': 2.5, 'line-opacity': 0.8 } })
  map.addLayer({
    id: 'track-points', type: 'circle', source: 'trackPoints',
    paint: { 'circle-radius': 3, 'circle-color': '#fff', 'circle-stroke-color': C.violet, 'circle-stroke-width': 1.8 },
  })

  // Shelter & hospital directory (only in the current view, from zoom 11): red hospitals,
  // green official-list shelters, teal cyclone shelters, grey candidate buildings.
  map.addLayer({
    id: 'facilities', type: 'circle', source: 'facilities', minzoom: 11,
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, ['match', ['get', 'group'], 'candidate', 2, 3], 16, ['match', ['get', 'group'], 'candidate', 5, 7]],
      'circle-color': ['match', ['get', 'group'], 'health', C.red, 'official', C.green, 'shelter', C.teal, '#94A3B8'],
      'circle-stroke-color': '#fff', 'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 11, 0.5, 16, 1.5],
      'circle-opacity': ['match', ['get', 'group'], 'candidate', 0.75, 0.95],
    },
  })
  map.addLayer({
    id: 'people', type: 'circle', source: 'people',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 1.8, 15, 5],
      'circle-color': ['match', ['get', 'status'], ...Object.entries(PERSON_COLORS).flat(), '#94A3B8'],
      'circle-opacity': 0.85,
    },
  })
  map.addLayer({
    id: 'shelters', type: 'circle', source: 'shelters',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, ['interpolate', ['linear'], ['get', 'capacity'], 250, 4.5, 800, 7.5], 15, 11],
      'circle-color': toneColor, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2,
    },
  })
  map.addLayer({
    id: 'tasks', type: 'circle', source: 'tasks',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['get', 'people'], 1, 9, 20, 20],
      'circle-color': ['match', ['get', 'status'], 'open', C.red, 'assigned', C.violet, 'en_route', C.blue, '#64748B'],
      'circle-opacity': 0.1,
      'circle-stroke-color': ['match', ['get', 'status'], 'open', C.red, 'assigned', C.violet, 'en_route', C.blue, '#64748B'],
      'circle-stroke-width': 2,
    },
  })
  map.addLayer({
    id: 'sensors', type: 'circle', source: 'sensors',
    paint: {
      'circle-radius': 6.5, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2,
      'circle-color': ['match', ['get', 'road_status'], 'flooded', C.blue, C.teal],
    },
  })

  map.addLayer({
    id: 'draft-fill', type: 'fill', source: 'draft', filter: ['==', ['geometry-type'], 'Polygon'],
    paint: { 'fill-color': C.blue, 'fill-opacity': 0.1 },
  })
  map.addLayer({
    id: 'draft-line', type: 'line', source: 'draft', filter: ['in', ['geometry-type'], ['literal', ['Polygon', 'LineString']]],
    paint: { 'line-color': C.blue, 'line-width': 2, 'line-dasharray': [1, 1] },
  })
  map.addLayer({
    id: 'edit-mids', type: 'circle', source: 'draft', filter: ['all', ['==', ['geometry-type'], 'Point'], ['==', ['get', 'kind'], 'mid']],
    paint: { 'circle-radius': 4, 'circle-color': '#fff', 'circle-stroke-color': C.blue, 'circle-stroke-width': 2, 'circle-opacity': 0.9 },
  })
  map.addLayer({
    id: 'draft-point', type: 'circle', source: 'draft', filter: ['all', ['==', ['geometry-type'], 'Point'], ['!=', ['get', 'kind'], 'mid']],
    paint: { 'circle-radius': 6, 'circle-color': '#fff', 'circle-stroke-color': C.ink, 'circle-stroke-width': 3 },
  })
  map.addLayer({
    id: 'selected', type: 'circle', source: 'selected',
    paint: { 'circle-radius': 16, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': C.blue, 'circle-stroke-width': 3 },
  })
}

// Only things with no inspector card get a popup; everything else opens in the right dock.
const POPUPS = {
  cells: (p) => `<b>${esc(p.name)}</b><br>Severity <b>${p.level}</b> (${Math.round(p.score * 100)}%)<br><small>${p.reasons || 'no warning signs'}</small>`,
  people: (p) => `<b>Citizen #${p.id}</b> · <b>${p.status}</b> (score ${p.score})<br>Battery ${p.battery === '' ? '-' : p.battery + '%'} · last ping ${fmtIST(p.last)}<br><small>${p.reasons}</small>`,
  'track-points': (p) => `<b>${esc(IMD_GRADES[p.grade] || p.grade || 'Low pressure area')}</b><br>${p.wind_kmh} km/h<br>${fmtIST(p.at)}`,
}
const SELECTABLE = { facilities: 'facilities', tasks: 'tasks', sensors: 'sensors', shelters: 'shelters', 'road-dots': 'roads', roads: 'roads', 'block-lines': 'roads', risk: 'risk', 'risk-blocked': 'risk', hazards: 'hazards' }
// What a hover card is shown for (most specific first). In "Add shelter" mode only buildings.
// Hazard zones answer on their border only: their fill covers whole districts and would never go quiet.
const HOVER_ORDER = ['tasks', 'sensors', 'shelters', 'facilities', 'road-dots', 'block-lines', 'people', 'track-points', 'roads',
  'risk', 'risk-blocked', 'routenet', 'hazards-line']
const HOVER_IN_SHELTER_TOOL = ['shelters', 'facilities']
const CLICK_ORDER = ['tasks', 'sensors', 'shelters', 'road-dots', 'block-lines', 'people', 'track-points', 'roads', 'risk', 'risk-blocked', 'facilities', 'hazards', 'cells']

// ---------- picking a real road (routing-graph edge) under the cursor ----------

function distPx(map, p, coords) {
  let best = Infinity
  for (let i = 0; i < coords.length - 1; i++) {
    const a = map.project(coords[i]), b = map.project(coords[i + 1])
    const dx = b.x - a.x, dy = b.y - a.y
    const t = Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / (dx * dx + dy * dy || 1)))
    best = Math.min(best, Math.hypot(p.x - a.x - t * dx, p.y - a.y - t * dy))
  }
  return best
}

const lines = (g) => (g.type === 'LineString' ? [g.coordinates] : g.type === 'MultiLineString' ? g.coordinates : [])
const same = (a, b) => Math.abs(a[0] - b[0]) < 1e-6 && Math.abs(a[1] - b[1]) < 1e-6

/** Joins the tile-clipped pieces of one edge back into a single line. */
function mergePieces(pieces) {
  const left = pieces.map((p) => [...p])
  let line = left.shift()
  let grew = true
  while (left.length && grew) {
    grew = false
    for (let i = 0; i < left.length; i++) {
      const p = left[i]
      if (same(line[line.length - 1], p[0])) line = [...line, ...p.slice(1)]
      else if (same(line[0], p[p.length - 1])) line = [...p, ...line.slice(1)]
      else if (same(line[line.length - 1], p[p.length - 1])) line = [...line, ...[...p].reverse().slice(1)]
      else if (same(line[0], p[0])) line = [...[...p].reverse(), ...line.slice(1)]
      else continue
      left.splice(i, 1)
      grew = true
      break
    }
  }
  return line
}

export function roadAt(map, point) {
  if (!map.getLayer('gh-roads')) return null
  const box = [[point.x - 8, point.y - 8], [point.x + 8, point.y + 8]]
  const hits = map.queryRenderedFeatures(box, { layers: ['gh-roads'] })
  let best = null
  for (const f of hits) {
    for (const c of lines(f.geometry)) {
      const d = distPx(map, point, c)
      if (!best || d < best.d) best = { d, f }
    }
  }
  if (!best) return null
  const id = best.f.properties.edge_id
  const pieces = map.querySourceFeatures('ghroads', { sourceLayer: 'roads', filter: ['==', ['get', 'edge_id'], id] })
    .flatMap((f) => lines(f.geometry))
  const coords = mergePieces(pieces.length ? pieces : lines(best.f.geometry))
  return { edge_id: id, name: best.f.properties.street_name || best.f.properties.name || '', road_class: best.f.properties.road_class || '', coords }
}

// Legend groups -> the map layers they switch on/off.
export const LAYER_GROUPS = {
  grid: ['cells', 'cells-line'],
  hazards: ['hazards', 'hazards-line'],
  shelters: ['shelters'],
  tasks: ['tasks'],
  people: ['people'],
  roads: ['roads', 'road-dots', 'block-lines', 'block-lines-casing'],
  routes: ['routenet'],
  facilities: ['facilities'],
  risk: ['risk', 'risk-blocked', 'risk-casing'],
  storm: ['track', 'track-points'],
}

export default function MapView({ data, focus, tool, onMapClick, onSelect, selected, draft, routes, hidden = {}, onMap, pick, roadMode, editor }) {
  const box = useRef(null)
  const map = useRef(null)
  const ready = useRef(false)
  const markers = useRef([])
  const built = useRef({})          // source id -> the inputs it was last built from
  // The click handler is bound once; these refs always hold the latest props.
  const latest = useRef({})
  const [hover, setHover] = useState(null)
  useEffect(() => {
    latest.current = { ...latest.current, tool, onMapClick, onSelect, roadMode, editor, data }
  })

  useEffect(() => {
    // Start over India (the live monitor); the first mode camera then jumps without a fly-in.
    const m = new Map({ container: box.current, style: BASE_STYLE, bounds: [[68, 7], [97, 35]], attributionControl: { compact: true } })
    m.addControl(new NavigationControl({ showCompass: false }), 'top-right')
    // North-up only: the weather canvas assumes an unrotated, unpitched map.
    m.dragRotate.disable()
    m.touchZoomRotate.disableRotation()
    m.keyboard.disableRotation()
    m.addControl(new ScaleControl({ unit: 'metric' }), 'bottom-right')
    // At country zoom, gauge markers shrink to dots (Chennai has 4 gauges within 30 km).
    const zoomClass = () => m.getContainer().classList.toggle('zoom-low', m.getZoom() < 6.5)
    m.on('zoomend', zoomClass)
    zoomClass()
    m.on('load', () => {
      addLayers(m)
      ready.current = true
      m.fire('suraksha:data')
    })
    m.on('click', (e) => {
      if (!ready.current) return
      const { tool: t, onMapClick: click, onSelect: select } = latest.current
      if (latest.current.suppressClick) {       // the click that ends a drag / freehand stroke
        latest.current.suppressClick = false
        return
      }
      if (t) {
        const road = t === 'road' && latest.current.roadMode === 'road' ? roadAt(m, e.point) : null
        let facility = null
        if (t === 'shelter') {
          // An existing shelter under the cursor opens its card instead of placing a second one on top.
          const near = [[e.point.x - 5, e.point.y - 5], [e.point.x + 5, e.point.y + 5]]
          const own = m.getLayer('shelters') && m.queryRenderedFeatures(near, { layers: ['shelters'] })[0]
          if (own) return select?.({ layer: 'shelters', id: own.properties.id })
          const hit = m.getLayer('facilities') && m.queryRenderedFeatures(near, { layers: ['facilities'] })[0]
          if (hit) facility = (latest.current.data.facilities || []).find((f) => String(f.id) === String(hit.properties.id)) || null
        }
        click?.({ lat: e.lngLat.lat, lon: e.lngLat.lng, road, facility })
        return
      }
      const box2 = [[e.point.x - 4, e.point.y - 4], [e.point.x + 4, e.point.y + 4]]
      const hit = m.queryRenderedFeatures(box2, { layers: CLICK_ORDER.filter((l) => m.getLayer(l)) })
      const f = CLICK_ORDER.map((l) => hit.find((h) => h.layer.id === l)).find(Boolean)
      if (!f) return
      if (SELECTABLE[f.layer.id]) {
        select?.({ layer: SELECTABLE[f.layer.id], id: f.properties.id })
      } else {
        new Popup({ maxWidth: '300px' }).setLngLat(e.lngLat).setHTML(POPUPS[f.layer.id](f.properties)).addTo(m)
      }
    })
    // Hover cards: throttled to one lookup per animation frame.
    let pending = null
    let hoverCursor = false                  // the cursor was changed by a hover card, not by a tool
    const unhover = () => {
      setHover(null)
      if (hoverCursor) m.getCanvas().style.cursor = latest.current.tool ? 'crosshair' : ''
      hoverCursor = false
    }
    const hoverAt = (point) => {
      const { tool: t, data: d } = latest.current
      if (t && t !== 'shelter') return setHover(null)
      const layers = (t === 'shelter' ? HOVER_IN_SHELTER_TOOL : HOVER_ORDER).filter((l) => m.getLayer(l) && m.getLayoutProperty(l, 'visibility') !== 'none')
      const hits = m.queryRenderedFeatures([[point.x - 5, point.y - 5], [point.x + 5, point.y + 5]], { layers })
      const f = layers.map((l) => hits.find((h) => h.layer.id === l)).find(Boolean)
      if (!f) return unhover()
      const info = hoverInfo(f.layer.id, f.properties, d, t)
      if (!info) return unhover()
      const c = m.getCanvas().getBoundingClientRect()
      const ring = f.geometry.type === 'Point' ? Object.values(m.project(f.geometry.coordinates)) : null
      setHover({ x: point.x, y: point.y, w: c.width, h: c.height, info, ring, key: `${f.layer.id}:${f.properties.id ?? f.properties.edge_id}` })
      m.getCanvas().style.cursor = t && f.layer.id === 'facilities' ? 'copy' : 'pointer'
      hoverCursor = true
    }
    m.on('mousemove', (e) => {
      if (!ready.current) return
      if (pending) cancelAnimationFrame(pending)
      const p = e.point
      pending = requestAnimationFrame(() => { pending = null; hoverAt(p) })
    })
    m.on('movestart', () => setHover(null))
    m.getCanvas().addEventListener('mouseleave', unhover)
    latest.current.hoverMarker = (props, el) => {
      const c = m.getCanvas().getBoundingClientRect(), r = el.getBoundingClientRect()
      const info = hoverInfo('gauges', props, latest.current.data)
      if (info) setHover({ x: r.left - c.left + 8, y: r.top - c.top + 8, w: c.width, h: c.height, info, ring: [r.left - c.left + 8, r.top - c.top + 9], key: `g:${props.id}` })
    }
    latest.current.unhover = () => setHover(null)
    CLICK_ORDER.forEach((l) => {
      m.on('mouseenter', l, () => !latest.current.tool && (m.getCanvas().style.cursor = 'pointer'))
      m.on('mouseleave', l, () => !latest.current.tool && (m.getCanvas().style.cursor = ''))
    })
    map.current = m
    if (import.meta.env.DEV) window.__map = m // handy for debugging in the browser console
    onMap?.(m)
    return () => m.remove()
  }, [])

  // Push new data into the map sources; HTML markers for the storm eye and river gauges.
  useEffect(() => {
    const m = map.current
    const apply = () => {
      if (!ready.current) return
      for (const [id, [inputs, build]] of Object.entries(SOURCES)) {
        const now = inputs(data)
        if (sameInputs(now, built.current[id])) continue
        built.current[id] = now
        m.getSource(id)?.setData(build(data))
      }
      m.getSource('selected')?.setData(fc(selectedPoint(selected, data)))
    }
    apply()
    m.on('suraksha:data', apply)
    return () => m.off('suraksha:data', apply)
  }, [data, selected])

  // HTML markers (storm eye, river gauges, river tags): rebuilt only when what they show changes,
  // so a gauge being hovered is not torn down by the next poll.
  useEffect(() => {
    const m = map.current
    const apply = () => {
      if (!ready.current) return
      markers.current.forEach((mk) => mk.remove())
      markers.current = []
      const s = data.storm?.latest
      if (s && !hidden.storm) {
        const el = document.createElement('div')
        el.className = 'storm-marker'
        el.innerHTML = `<div class="storm-eye"></div><div class="storm-label">${esc(s.grade || 'LOW')} · ${s.wind_kt ?? '-'} kt</div>`
        markers.current.push(new Marker({ element: el }).setLngLat([s.lon, s.lat]).addTo(m))
      }
      // Live mode: All-India river gauges (Flood Hub style severity + trend), clickable.
      if (!hidden.gauges) {
        for (const g of data.live?.gauges || []) {
          const el = document.createElement('button')
          el.className = `gauge-tag sev-${g.severity}`
          el.title = `${g.river} at ${g.name}: ${g.severity.replace('_', ' ').toLowerCase()}, ${g.trend.toLowerCase()}`
          el.innerHTML = `<i style="background:${GAUGE_COLORS[g.severity]}"></i><span class="lbl">${esc(g.river.split(' ')[0])} ${TREND_ARROW[g.trend]} ${g.ratio_to_normal ?? '-'}×</span>`
          el.addEventListener('click', (ev) => {
            ev.stopPropagation()
            latest.current.onSelect?.({ layer: 'gauges', id: g.id })
          })
          el.removeAttribute('title')
          el.addEventListener('mouseenter', () => latest.current.hoverMarker?.({ id: g.id }, el))
          el.addEventListener('mouseleave', () => latest.current.unhover?.())
          markers.current.push(new Marker({ element: el, anchor: 'left', offset: [-5, 0] }).setLngLat([g.lon, g.lat]).addTo(m))
        }
      }
      if (!hidden.rivers) {
        for (const r of data.rivers?.rivers || []) {
          const el = document.createElement('div')
          const x = r.times_normal ?? 0
          el.className = 'river-tag' + (x >= 10 ? ' danger' : x >= 3 ? ' warn' : '')
          el.innerHTML = `<i></i>${esc(r.name.split(' ')[0])} ${r.times_normal ?? '-'}×`
          // Offset to the side of the gauge cell so the tag does not sit on top of shelters.
          markers.current.push(new Marker({ element: el, anchor: 'left', offset: [6, 0] }).setLngLat([r.lon, r.lat]).addTo(m))
        }
      }
    }
    apply()
    m.on('suraksha:data', apply)
    return () => m.off('suraksha:data', apply)
  }, [data.storm?.latest, data.live?.gauges, data.rivers, hidden.rivers, hidden.storm, hidden.gauges]) // eslint-disable-line react-hooks/exhaustive-deps

  // Layer switches from the legend.
  useEffect(() => {
    const m = map.current
    const apply = () => {
      if (!ready.current) return
      for (const [group, layers] of Object.entries(LAYER_GROUPS)) {
        layers.forEach((l) => m.getLayer(l) && m.setLayoutProperty(l, 'visibility', hidden[group] ? 'none' : 'visible'))
      }
    }
    apply()
    m.on('suraksha:data', apply)
    return () => m.off('suraksha:data', apply)
  }, [hidden])

  // Mark-road tool: show the routing graph's roads and highlight the one under the cursor.
  useEffect(() => {
    const m = map.current
    if (!m) return undefined
    const on = tool === 'road' && roadMode === 'road'
    const apply = () => {
      if (!ready.current) return
      for (const l of ['gh-roads', 'gh-roads-hover']) m.setLayoutProperty(l, 'visibility', on ? 'visible' : 'none')
      m.getSource('pick')?.setData(fc(pick ? [{ type: 'Feature', geometry: { type: 'LineString', coordinates: pick }, properties: {} }] : []))
    }
    const hover = (e) => {
      const r = roadAt(m, e.point)
      m.setFilter('gh-roads-hover', ['==', ['get', 'edge_id'], r ? r.edge_id : -1])
    }
    apply()
    m.on('suraksha:data', apply)
    if (on) m.on('mousemove', hover)
    return () => {
      m.off('suraksha:data', apply)
      m.off('mousemove', hover)
    }
  }, [tool, roadMode, pick])

  // Shape editor: drag a corner, drag a midpoint to insert one, right-click a corner to delete
  // it, or (freehand) hold the mouse down and trace. Bound once; reads the latest editor via ref.
  useEffect(() => {
    const m = map.current
    if (!m) return undefined
    let drag = null
    const ll = (e) => ({ lat: e.lngLat.lat, lon: e.lngLat.lng })
    const hitAt = (p) => (m.getLayer('draft-point') ? m.queryRenderedFeatures([[p.x - 7, p.y - 7], [p.x + 7, p.y + 7]],
      { layers: ['draft-point', 'edit-mids'] }) : [])
    const down = (e) => {
      const ed = latest.current.editor
      if (!ed || (e.originalEvent && e.originalEvent.button !== 0)) return
      if (ed.freehand) {
        drag = { free: [ll(e)] }
      } else {
        const hits = hitAt(e.point)
        const v = hits.find((h) => h.properties.kind === 'v'), mid = hits.find((h) => h.properties.kind === 'mid')
        if (v) drag = { i: v.properties.i }
        else if (mid) {
          ed.insert(mid.properties.i, ll(e))
          drag = { i: mid.properties.i + 1 }
        } else return
      }
      e.preventDefault()
      m.dragPan.disable()
    }
    const move = (e) => {
      if (!drag) return
      const ed = latest.current.editor
      if (drag.free) {
        drag.free.push(ll(e))
        if (drag.free.length % 4 === 0) ed?.stroke(drag.free.slice())
      } else ed?.move(drag.i, ll(e))
      drag.moved = true
    }
    const up = () => {
      if (!drag) return
      const ed = latest.current.editor
      if (drag.free && drag.free.length > 2) ed?.stroke(simplify(drag.free, Math.max(4, 40 / 2 ** (m.getZoom() - 12))))
      if (drag.moved || drag.free) latest.current.suppressClick = true
      drag = null
      m.dragPan.enable()
    }
    const context = (e) => {
      const ed = latest.current.editor
      if (!ed) return
      const v = hitAt(e.point).find((h) => h.properties.kind === 'v')
      if (v) {
        e.preventDefault()
        ed.remove(v.properties.i)
      }
    }
    m.on('mousedown', down)
    m.on('mousemove', move)
    m.on('mouseup', up)
    m.on('contextmenu', context)
    return () => {
      m.off('mousedown', down)
      m.off('mousemove', move)
      m.off('mouseup', up)
      m.off('contextmenu', context)
    }
  }, [])

  // Drafts (points / polygons being placed with a tool) and test routes.
  useEffect(() => {
    const m = map.current
    const apply = () => {
      if (!ready.current) return
      m.getSource('draft')?.setData(fc(draft || []))
      m.getSource('route')?.setData(fc(routes || []))
    }
    apply()
    m.getCanvas().style.cursor = tool ? 'crosshair' : ''
    m.on('suraksha:data', apply)
    return () => m.off('suraksha:data', apply)
  }, [draft, routes, tool])

  // Camera requests from the top bar and the dock.
  useEffect(() => {
    const m = map.current
    if (!m || !focus) return
    if (focus.kind === 'storm' && data.storm?.points?.length) {
      const b = new LngLatBounds()
      data.storm.points.forEach((p) => b.extend([p.lon, p.lat]))
      b.extend(CHENNAI)
      m.fitBounds(b, { padding: 80, duration: 1200 })
    } else if (focus.kind === 'city') {
      m.flyTo({ center: CHENNAI, zoom: 10.3, duration: 1200 })
    } else if (focus.kind === 'bounds') {
      m.fitBounds(focus.bounds, { padding: 90, duration: focus.instant ? 0 : 1000, maxZoom: 15 })
    } else if (focus.kind === 'point') {
      m.flyTo({ center: [focus.lon, focus.lat], zoom: focus.zoom || 14, duration: 1000 })
    }
  }, [focus]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <>
      <div ref={box} className="map" />
      <HoverCard hover={hover} />
    </>
  )
}
