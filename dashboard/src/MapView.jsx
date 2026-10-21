// The operations map: every live layer on a quiet CARTO Positron base map.
import { useEffect, useRef, useState } from 'react'
import { HoverCard, hoverInfo } from './Hover'
import { LngLatBounds, Map, Marker, NavigationControl, Popup, ScaleControl } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { C, GAUGE_COLORS, IMD_GRADES, LEVEL_COLORS, PERSON_COLORS, TREND_ARROW, fmtIST, shelterFill } from './api'
import { simplify } from './geo'
import { cycloneElement, stormAt } from './Cyclone'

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
  shelters: [(d) => [d.shelters, Boolean(d.emergency)], (d) => fc((d.shelters || [])
    .filter((s) => s.status !== 'closed' && (d.emergency || s.kind === 'official')).map((s) => pt(s.lon, s.lat, {
    id: s.id, capacity: s.capacity, status: s.status, kind: s.kind || 'official',
    tone: s.status === 'closed' || shelterFill(s) >= 1 ? 'red' : shelterFill(s) > 0.8 ? 'amber' : 'blue',
  })))],
  sensors: [(d) => [d.sensors], (d) => fc((d.sensors || []).map((n) => pt(n.lon, n.lat, {
    id: n.id, name: n.name, water_cm: n.water_cm ?? '', threshold_cm: n.threshold_cm, road_status: n.road_status,
  })))],
  people: [(d) => [d.people], (d) => fc((d.people || []).map((p) => pt(p.lon, p.lat, {
    id: p.id, status: p.status, score: p.score, battery: p.battery ?? '', last: p.last_ping_at || '',
    reasons: p.reasons.map(esc).join('<br>'),
  })))],
  tasks: [(d) => [d.tasks], (d) => fc((d.tasks || []).map((t) => pt(t.lon, t.lat, {
    id: t.id, people: t.people.length, status: t.status, kind: t.kind || 'cluster',
    sos: (t.reasons || []).some((r) => /SOS/.test(r)),
  })))],
  reports: [(d) => [d.reports], (d) => fc((d.reports || []).map((r) => pt(r.lon, r.lat, { id: r.id, kind: r.kind, status: r.status })))],
  // Rescue teams where their phones last reported, and a dashed line to each task they are working on.
  teams: [(d) => [d.teams], (d) => fc((d.teams || []).filter((t) => t.lat !== null).map((t) => pt(t.lon, t.lat, {
    id: t.id, name: t.name, kind: t.kind, status: t.status })))],
  teamLinks: [(d) => [d.teams, d.tasks], (d) => {
    const tasks = Object.fromEntries((d.tasks || []).map((t) => [t.id, t]))
    return fc((d.teams || []).filter((t) => t.lat !== null).flatMap((t) => t.tasks.filter((id) => tasks[id]).map((id) => ({
      type: 'Feature', properties: { team: t.id, task: id },
      geometry: { type: 'LineString', coordinates: [[t.lon, t.lat], [tasks[id].lon, tasks[id].lat]] },
    }))))
  }],
}
const sameInputs = (a, b) => a && b && a.length === b.length && a.every((x, i) => x === b[i])

/** Where a selected item sits, for the highlight ring. */
function selectedPoint(sel, data) {
  if (!sel) return []
  const find = (list) => (list || []).find((x) => String(x.id) === String(sel.id))
  let at = null
  if (sel.layer === 'shelters' || sel.layer === 'tasks' || sel.layer === 'sensors' || sel.layer === 'reports') {
    const x = find({ shelters: data.shelters, tasks: data.tasks, sensors: data.sensors, reports: data.reports }[sel.layer])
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

// People: a person seen for the first time springs in (all of them at once when the phones start
// reporting); a person whose fix moved glides there instead of jumping. One rAF loop at ~30 fps while
// something moves, nothing at all otherwise. The first data after the page opens is drawn as it is.
const POP_MS = 1100, GLIDE_MS = 2800          // glide ~ one fast-replay refresh (3 s): motion looks continuous
const springOut = (f) => 1 + Math.sin(f * Math.PI * 2.4) * Math.exp(-4.2 * f) * 0.9   // 0 -> overshoot -> settle at 1
const dotScale = (f) => Math.max(0, 1 - Math.cos(f * Math.PI * 3) * Math.exp(-5 * f))   // 0 -> 1.3 -> 0.9 -> 1
const peopleRadius = (k = 1) => ['interpolate', ['linear'], ['zoom'], 10, 1.8 * k, 15, 5 * k]
function makePeopleAnimator() {
  let pos = null                 // id -> [lon, lat] as last drawn
  let raf = null, last = 0
  let glide = null               // { t0, from: Map(id -> [lon,lat]), fc }
  let pop = null                 // { t0, fc }
  const frame = (m) => {
    raf = null
    const now = performance.now()
    if (now - last < 30) { raf = requestAnimationFrame(() => frame(m)); return }
    last = now
    let busy = false
    if (glide) {
      const f = Math.min(1, (now - glide.t0) / GLIDE_MS), e = f   // linear: one glide runs into the next
      const feats = glide.fc.features.map((ft) => {
        const a = glide.from.get(ft.properties.id), b = ft.geometry.coordinates
        if (!a) return ft
        return { ...ft, geometry: { type: 'Point', coordinates: [a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e] } }
      })
      m.getSource('people')?.setData({ type: 'FeatureCollection', features: feats })
      if (f >= 1) glide = null; else busy = true
    }
    if (pop) {
      const f = Math.min(1, (now - pop.t0) / POP_MS)
      const z = m.getZoom(), base = z <= 10 ? 1.8 : z >= 15 ? 5 : 1.8 + (z - 10) * 0.64
      m.setPaintProperty('people-pop', 'circle-radius', base * (1.4 + 3.2 * f) * springOut(f))
      m.setPaintProperty('people-pop', 'circle-stroke-opacity', 0.85 * (1 - f))
      // the dots themselves jiggle: grow from nothing, overshoot, settle (only while everyone is new)
      if (pop.all) m.setPaintProperty('people', 'circle-radius', peopleRadius(f >= 1 ? 1 : dotScale(f)))
      if (f >= 1) { pop = null; m.getSource('peoplePop')?.setData({ type: 'FeatureCollection', features: [] }) } else busy = true
    }
    if (busy) raf = requestAnimationFrame(() => frame(m))
  }
  return {
    update(m, fc) {
      const next = new globalThis.Map(fc.features.map((f) => [f.properties.id, f.geometry.coordinates]))
      if (pos === null) { pos = next; m.getSource('people')?.setData(fc); return }
      const born = fc.features.filter((f) => !pos.has(f.properties.id))
      const moved = fc.features.some((f) => {
        const a = pos.get(f.properties.id), b = f.geometry.coordinates
        return a && (a[0] !== b[0] || a[1] !== b[1]) && Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]) < 0.05   // far jumps: no glide
      })
      // the glide starts from where each dot is drawn right now (a glide still running included)
      const from = glide ? new globalThis.Map(pos) : pos
      if (moved) glide = { t0: performance.now(), from, fc }
      else { glide = null; m.getSource('people')?.setData(fc) }
      if (born.length) {
        pop = { t0: performance.now(), fc: { type: 'FeatureCollection', features: born }, all: born.length > fc.features.length * 0.8 }
        m.getSource('peoplePop')?.setData(pop.fc)
      }
      pos = next
      if ((glide || pop) && !raf) raf = requestAnimationFrame(() => frame(m))
    },
  }
}

// Rescue team markers: a round badge in the team's status colour with its kind drawn inside
// (boat, vehicle, medical cross, supply box), drawn once on a canvas per kind x status.
const TEAM_STATUS_COLOR = { sos: C.red, backup: C.amber, available: C.green, off_duty: '#94A3B8', busy: C.violet }
const TEAM_GLYPHS = {
  boat: (g) => { g.beginPath(); g.moveTo(-9, 1); g.lineTo(9, 1); g.lineTo(6, 7); g.lineTo(-6, 7); g.closePath(); g.fill()
    g.fillRect(-1, -9, 2, 10); g.beginPath(); g.moveTo(1, -9); g.lineTo(8, -1); g.lineTo(1, -1); g.closePath(); g.fill() },
  vehicle: (g) => { g.fillRect(-9, -3, 18, 7); g.fillRect(-5, -8, 10, 6); g.beginPath(); g.arc(-5, 6, 2.6, 0, 7); g.arc(5, 6, 2.6, 0, 7); g.fill() },
  medical: (g) => { g.fillRect(-2.6, -8, 5.2, 16); g.fillRect(-8, -2.6, 16, 5.2) },
  supply: (g) => { g.fillRect(-8, -6, 16, 13); g.clearRect(-1, -6, 2, 13); g.clearRect(-8, -1.5, 16, 2) },
}
function addTeamIcons(map) {
  const px = 2, R = 15
  for (const [kind, draw] of Object.entries(TEAM_GLYPHS)) {
    for (const [status, color] of Object.entries(TEAM_STATUS_COLOR)) {
      const c = document.createElement('canvas'); c.width = c.height = (R * 2 + 6) * px
      const g = c.getContext('2d'); g.scale(px, px); g.translate(R + 3, R + 3)
      g.shadowColor = 'rgba(15,23,42,0.35)'; g.shadowBlur = 4; g.shadowOffsetY = 1
      g.fillStyle = '#fff'; g.beginPath(); g.arc(0, 0, R + 1.5, 0, 7); g.fill(); g.shadowColor = 'transparent'
      g.fillStyle = color; g.beginPath(); g.arc(0, 0, R - 1, 0, 7); g.fill()
      g.fillStyle = '#fff'; draw(g)
      map.addImage(`team-${kind}-${status}`, g.getImageData(0, 0, c.width, c.height), { pixelRatio: px })
    }
  }
}

function addLayers(map) {
  addTeamIcons(map)
  ;['cells', 'zone', 'hazards', 'roads', 'risk', 'route', 'track', 'trackPoints', 'shelters', 'sensors', 'people',
    'tasks', 'draft', 'roadDots', 'selected', 'blockLines', 'routenet', 'highlight', 'pick', 'facilities', 'reports', 'teams', 'teamLinks', 'peoplePop'].forEach((id) => map.addSource(id, { type: 'geojson', data: fc([]) }))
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
    paint: { 'fill-color': ['interpolate', ['linear'], ['get', 'severity'], 0.2, '#FCA5A5', 0.6, '#EF4444', 1, '#B91C1C'],
      // lighter when zoomed in, so the streets and the people inside stay readable
      'fill-opacity': ['interpolate', ['linear'], ['zoom'], 10, 0.3, 13, 0.16, 15, 0.1] },
  })
  map.addLayer({ id: 'hazards-line', type: 'line', source: 'hazards', paint: { 'line-color': '#B91C1C', 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 1.4, 14, 2.4], 'line-opacity': 0.85 } })
  map.addLayer({ id: 'zone', type: 'line', source: 'zone', paint: { 'line-color': C.red, 'line-width': 2, 'line-dasharray': [3, 2], 'line-opacity': 0.7 } })

  // Evacuation route network: every road people were told to walk, wider = more people on it.
  map.addLayer({
    id: 'routenet', type: 'line', source: 'routenet', layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: {
      // hidden until people are on the map, then faded in (MapView: "routes appear after the people")
      'line-color': C.teal, 'line-opacity': 0, 'line-opacity-transition': { duration: 1800, delay: 700 },
      'line-width': ['interpolate', ['linear'], ['get', 'people'], 1, 1.2, 10, 3, 40, 6, 120, 10],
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
      // Hospitals are never shelters: small white dots with a blue ring (red is for danger only).
      'circle-color': ['match', ['get', 'group'], 'health', '#FFFFFF', 'official', C.green, 'shelter', C.teal, '#94A3B8'],
      'circle-stroke-color': ['match', ['get', 'group'], 'health', C.blue, '#fff'],
      'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 11, ['match', ['get', 'group'], 'health', 1.2, 0.5], 16, ['match', ['get', 'group'], 'health', 1.8, 1.5]],
      'circle-opacity': ['match', ['get', 'group'], 'candidate', 0.75, 0.95],
    },
  })
  // People who just appeared: a dot that springs in (overshoots, settles) and a ring that spreads out.
  map.addLayer({
    id: 'people-pop', type: 'circle', source: 'peoplePop',
    paint: {
      'circle-radius': 0, 'circle-color': 'rgba(0,0,0,0)',
      'circle-stroke-color': ['match', ['get', 'status'], ...Object.entries(PERSON_COLORS).flat(), '#94A3B8'],
      'circle-stroke-width': 2, 'circle-stroke-opacity': 0,
    },
  })
  map.addLayer({
    id: 'people', type: 'circle', source: 'people',
    paint: {
      'circle-radius': peopleRadius(),
      'circle-color': ['match', ['get', 'status'], ...Object.entries(PERSON_COLORS).flat(), '#94A3B8'],
      'circle-opacity': 0.85,
    },
  })
  map.addLayer({
    id: 'shelters', type: 'circle', source: 'shelters',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, ['interpolate', ['linear'], ['get', 'capacity'], 250, 4.5, 800, 7.5], 15, 11],
      // open = filled; standby official = white with a green ring (waiting for an emergency);
      // relief camp = filled with a dark ring
      'circle-color': ['case', ['==', ['get', 'status'], 'standby'], '#FFFFFF', toneColor],
      'circle-stroke-color': ['case', ['==', ['get', 'status'], 'standby'], C.green, ['==', ['get', 'kind'], 'camp'], C.ink, '#fff'],
      'circle-stroke-width': ['case', ['==', ['get', 'status'], 'standby'], 2.5, ['==', ['get', 'kind'], 'camp'], 3, 2],
    },
  })
  // SOS still waiting for help: an expanding ring that keeps the eye on it (animated in MapView).
  map.addLayer({
    id: 'tasks-pulse', type: 'circle', source: 'tasks',
    filter: ['all', ['get', 'sos'], ['in', ['get', 'status'], ['literal', ['open', 'assigned']]]],
    paint: { 'circle-radius': 12, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': C.red, 'circle-stroke-width': 2.5, 'circle-stroke-opacity': 0.6 },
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

  // Citizen reports: orange = new, violet = verified (shown to citizens), grey = turned into a road block
  map.addLayer({
    id: 'reports', type: 'circle', source: 'reports',
    paint: {
      'circle-radius': 7.5, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2.5,
      'circle-color': ['match', ['get', 'status'], 'verified', C.violet, 'blocked', '#64748B', '#F97316'],
    },
  })

  map.addLayer({
    id: 'team-links', type: 'line', source: 'teamLinks',
    paint: { 'line-color': C.violet, 'line-width': 2, 'line-dasharray': [2, 1.5], 'line-opacity': 0.8 },
  })
  map.addLayer({
    id: 'teams', type: 'symbol', source: 'teams',
    layout: {
      'icon-image': ['concat', 'team-', ['match', ['get', 'kind'], ['boat', 'vehicle', 'medical', 'supply'], ['get', 'kind'], 'vehicle'], '-',
        ['match', ['get', 'status'], ['sos', 'backup', 'available', 'off_duty'], ['get', 'status'], 'busy']],
      'icon-size': ['interpolate', ['linear'], ['zoom'], 10, 0.75, 14, 1.05],
      'icon-allow-overlap': true, 'icon-ignore-placement': true,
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
  // Declaring, shelter step: official shelters (green = will open, white ring = left on standby),
  // directory buildings (grey; suggested ones bigger; green once added) and relief camps (dark ring).
  map.addLayer({
    // Unsuggested buildings (hundreds of them) only from zoom 13, so empty spots for camps stay clickable.
    id: 'plan-pts', type: 'circle', source: 'draft',
    filter: ['all', ['==', ['get', 'kind'], 'plan'], ['any', ['!=', ['get', 'type'], 'candidate'], ['get', 'on'], ['>=', ['zoom'], 13]]],
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 10,
        ['match', ['get', 'type'], 'candidate', ['case', ['get', 'on'], 5, 2.5], 'suggested', ['case', ['get', 'on'], 6, 4], 6.5],
        15, ['match', ['get', 'type'], 'candidate', ['case', ['get', 'on'], 10, 5], 'suggested', ['case', ['get', 'on'], 11, 8], 12]],
      'circle-color': ['case', ['get', 'on'], C.green, ['==', ['get', 'type'], 'official'], '#FFFFFF',
        ['==', ['get', 'type'], 'suggested'], '#64748B', '#94A3B8'],
      'circle-stroke-color': ['match', ['get', 'type'], 'official', ['case', ['get', 'on'], '#fff', C.green], 'camp', C.ink, '#fff'],
      'circle-stroke-width': ['match', ['get', 'type'], 'official', ['case', ['get', 'on'], 2, 2.5], 'camp', 3, ['case', ['get', 'on'], 2, 1]],
      'circle-opacity': ['match', ['get', 'type'], 'candidate', ['case', ['get', 'on'], 1, 0.7], 1],
    },
  })
  map.addLayer({
    id: 'draft-point', type: 'circle', source: 'draft', filter: ['all', ['==', ['geometry-type'], 'Point'], ['!', ['in', ['get', 'kind'], ['literal', ['mid', 'plan']]]]],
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
const SELECTABLE = { reports: 'reports', facilities: 'facilities', tasks: 'tasks', sensors: 'sensors', shelters: 'shelters', 'road-dots': 'roads', roads: 'roads', 'block-lines': 'roads', risk: 'risk', 'risk-blocked': 'risk', hazards: 'hazards' }
// What a hover card is shown for (most specific first). In "Add shelter" mode only buildings.
// Hazard zones answer on their border only: their fill covers whole districts and would never go quiet.
const HOVER_ORDER = ['teams', 'tasks', 'reports', 'sensors', 'shelters', 'facilities', 'road-dots', 'block-lines', 'people', 'track-points', 'roads',
  'risk', 'risk-blocked', 'routenet', 'hazards-line']
const HOVER_IN_SHELTER_TOOL = ['shelters', 'facilities']
const CLICK_ORDER = ['tasks', 'reports', 'sensors', 'shelters', 'road-dots', 'block-lines', 'people', 'track-points', 'roads', 'risk', 'risk-blocked', 'facilities', 'hazards', 'cells']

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
  tasks: ['tasks', 'tasks-pulse', 'teams', 'team-links'],
  people: ['people', 'people-pop'],
  roads: ['roads', 'road-dots', 'block-lines', 'block-lines-casing'],
  routes: ['routenet'],
  facilities: ['facilities'],
  risk: ['risk', 'risk-blocked', 'risk-casing'],
  storm: ['track', 'track-points'],
}

const PLAN_KIND = { official: 'OFFICIAL SHELTER', suggested: 'BUILDING (SUGGESTED)', candidate: 'BUILDING', camp: 'RELIEF CAMP (TEMPORARY)' }
/** Hover card for a point of the declare wizard's shelter step. */
function planHover(p) {
  const on = p.on === true || p.on === 'true'
  const hint = p.type === 'camp' ? 'Click to remove this camp' : p.type === 'official'
    ? (on ? 'Opens at declaration. Click to leave it on standby' : 'Stays on standby. Click to open it at declaration')
    : (on ? 'Opens at declaration. Click to remove' : 'Click to open it as a shelter at declaration')
  return { kind: PLAN_KIND[p.type] || 'SHELTER', title: p.name || 'Shelter', tone: on ? 'green' : 'neutral',
    badges: [[on ? 'CHOSEN' : p.type === 'official' ? 'STANDBY' : 'NOT CHOSEN', on ? 'green' : 'neutral']],
    rows: [['Places', Number(p.cap).toLocaleString('en-IN')]], hint }
}

export default function MapView({ data, focus, tool, onMapClick, onSelect, selected, draft, routes, hidden = {}, onMap, pick, roadMode, editor, planning }) {
  const box = useRef(null)
  const map = useRef(null)
  const ready = useRef(false)
  const markers = useRef([])
  const built = useRef({})          // source id -> the inputs it was last built from
  // The click handler is bound once; these refs always hold the latest props.
  const latest = useRef({})
  const [hover, setHover] = useState(null)
  useEffect(() => {
    latest.current = { ...latest.current, tool, onMapClick, onSelect, roadMode, editor, data, planning }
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
      // SOS pulse: ~12 updates a second is smooth enough and costs nothing; the map repaints only that layer.
      const t0 = performance.now()
      const pulse = () => {
        if (!m.getLayer('tasks-pulse')) return
        const f = ((performance.now() - t0) % 1600) / 1600
        m.setPaintProperty('tasks-pulse', 'circle-radius', 10 + f * 22)
        m.setPaintProperty('tasks-pulse', 'circle-stroke-opacity', 0.75 * (1 - f))
      }
      const id = setInterval(pulse, 80)
      m.once('remove', () => clearInterval(id))
    })
    m.on('click', (e) => {
      if (!ready.current) return
      const { tool: t, onMapClick: click, onSelect: select } = latest.current
      if (latest.current.suppressClick) {       // the click that ends a drag / freehand stroke
        latest.current.suppressClick = false
        return
      }
      if (t && latest.current.planning) {
        const near = [[e.point.x - 6, e.point.y - 6], [e.point.x + 6, e.point.y + 6]]
        const hit = m.getLayer('plan-pts') && m.queryRenderedFeatures(near, { layers: ['plan-pts'] })[0]
        click?.(hit ? { plan: hit.properties.pid } : { lat: e.lngLat.lat, lon: e.lngLat.lng })
        return
      }
      if (t) {
        const road = t === 'road' && latest.current.roadMode === 'road' ? roadAt(m, e.point) : null
        let facility = null
        if (t === 'shelter') {
          // An existing shelter under the cursor opens its card instead of placing a second one on top.
          const near = [[e.point.x - 5, e.point.y - 5], [e.point.x + 5, e.point.y + 5]]
          const own = m.getLayer('shelters') && m.queryRenderedFeatures(near, { layers: ['shelters'] })[0]
          if (own && own.properties.status !== 'standby') return select?.({ layer: 'shelters', id: own.properties.id })
          // a standby official shelter: one click opens it for this emergency
          if (own) {
            const shelter = (latest.current.data.shelters || []).find((x) => String(x.id) === String(own.properties.id))
            return click?.({ lat: e.lngLat.lat, lon: e.lngLat.lng, shelter })
          }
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
      const { tool: t, data: d, planning: pl } = latest.current
      if (pl) {
        const hit = m.getLayer('plan-pts') && m.queryRenderedFeatures([[point.x - 6, point.y - 6], [point.x + 6, point.y + 6]], { layers: ['plan-pts'] })[0]
        if (!hit) return unhover()
        const c = m.getCanvas().getBoundingClientRect()
        setHover({ x: point.x, y: point.y, w: c.width, h: c.height, info: planHover(hit.properties),
          ring: Object.values(m.project(hit.geometry.coordinates)), key: `plan:${hit.properties.pid}` })
        m.getCanvas().style.cursor = 'pointer'
        hoverCursor = true
        return
      }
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
        if (id === 'people') peopleAnim.current.update(m, build(data))
        else m.getSource(id)?.setData(build(data))
      }
      m.getSource('selected')?.setData(fc(selectedPoint(selected, data)))
    }
    apply()
    m.on('suraksha:data', apply)
    return () => m.off('suraksha:data', apply)
  }, [data, selected])

  // People on the map: new ones spring in, moved ones glide to their new fix (see makePeopleAnimator);
  // the evacuation routes fade in once somebody is on the map.
  const peopleAnim = useRef(makePeopleAnimator())
  const anyone = (data.people || []).length > 0
  useEffect(() => {
    const m = map.current
    const apply = () => { if (ready.current && m.getLayer('routenet')) m.setPaintProperty('routenet', 'line-opacity', anyone ? 0.5 : 0) }
    apply()
    m.on('suraksha:data', apply)
    return () => m.off('suraksha:data', apply)
  }, [anyone])

  // The cyclone: one marker kept for the whole session (its clouds keep turning smoothly), moved to
  // where the track puts the storm at this moment of the replay (between two 3-hourly fixes).
  const cyclone = useRef(null)
  useEffect(() => {
    const m = map.current
    const apply = () => {
      if (!ready.current) return
      const s = hidden.storm ? null : stormAt(data.storm?.points, data.storm?.now) || data.storm?.latest
      if (!s) { cyclone.current?.remove(); cyclone.current = null; return }
      if (!cyclone.current) {
        const el = cycloneElement()
        const mk = new Marker({ element: el }).setLngLat([s.lon, s.lat]).addTo(m)
        const onZoom = () => el.place(m, mk.storm)
        m.on('zoom', onZoom)
        mk.remove = ((rm) => () => { m.off('zoom', onZoom); return rm.call(mk) })(mk.remove)
        cyclone.current = mk
      }
      cyclone.current.storm = s
      cyclone.current.setLngLat([s.lon, s.lat])
      cyclone.current.getElement().place(m, s)
    }
    apply()
    m.on('suraksha:data', apply)
    return () => m.off('suraksha:data', apply)
  }, [data.storm, hidden.storm])

  // HTML markers (river gauges, river tags): rebuilt only when what they show changes,
  // so a gauge being hovered is not torn down by the next poll.
  useEffect(() => {
    const m = map.current
    const apply = () => {
      if (!ready.current) return
      markers.current.forEach((mk) => mk.remove())
      markers.current = []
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
  }, [data.live?.gauges, data.rivers, hidden.rivers, hidden.gauges]) // eslint-disable-line react-hooks/exhaustive-deps

  // Layer switches from the legend.
  useEffect(() => {
    const m = map.current
    const apply = () => {
      if (!ready.current) return
      for (const [group, layers] of Object.entries(LAYER_GROUPS)) {
        // The directory is off by default (hundreds of hospital dots), but the Add-shelter tool always shows it.
        const off = (hidden[group] && !(group === 'facilities' && tool === 'shelter')) || (planning && (group === 'shelters' || group === 'facilities'))
        layers.forEach((l) => m.getLayer(l) && m.setLayoutProperty(l, 'visibility', off ? 'none' : 'visible'))
      }
    }
    apply()
    m.on('suraksha:data', apply)
    return () => m.off('suraksha:data', apply)
  }, [hidden, planning, tool])

  // Add-shelter tool: hospitals hidden (never shelters), possible shelters drawn bigger.
  useEffect(() => {
    const m = map.current
    if (!m) return undefined
    const apply = () => {
      if (!ready.current || !m.getLayer('facilities')) return
      const on = tool === 'shelter'
      m.setFilter('facilities', on ? ['!=', ['get', 'group'], 'health'] : null)
      m.setPaintProperty('facilities', 'circle-radius', on
        ? ['interpolate', ['linear'], ['zoom'], 11, 4, 16, 9]
        : ['interpolate', ['linear'], ['zoom'], 11, ['match', ['get', 'group'], 'candidate', 2, 3], 16, ['match', ['get', 'group'], 'candidate', 5, 7]])
      m.setPaintProperty('facilities', 'circle-stroke-color', on ? '#334155' : ['match', ['get', 'group'], 'health', C.blue, '#fff'])
    }
    apply()
    m.on('suraksha:data', apply)
    return () => m.off('suraksha:data', apply)
  }, [tool])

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
      m.fitBounds(focus.bounds, { padding: focus.padding ?? 90, duration: focus.instant ? 0 : 1000, maxZoom: 15 })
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
