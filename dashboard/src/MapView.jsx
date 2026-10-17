// The operations map: every live layer on a quiet CARTO Positron base map.
import { useEffect, useRef } from 'react'
import { LngLatBounds, Map, Marker, NavigationControl, Popup, ScaleControl } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { C, GAUGE_COLORS, IMD_GRADES, LEVEL_COLORS, PERSON_COLORS, TREND_ARROW, fmtIST, shelterFill } from './api'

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

function toGeoJSON(data) {
  const CELL_HALF = (data.severity?.cell_deg || 0.1) / 2 // weather grid spacing differs per scenario
  const cells = (data.severity?.cells || []).map((c) => ({
    type: 'Feature',
    geometry: {
      type: 'Polygon',
      coordinates: [[
        [c.lon - CELL_HALF, c.lat - CELL_HALF], [c.lon + CELL_HALF, c.lat - CELL_HALF],
        [c.lon + CELL_HALF, c.lat + CELL_HALF], [c.lon - CELL_HALF, c.lat + CELL_HALF],
        [c.lon - CELL_HALF, c.lat - CELL_HALF],
      ]],
    },
    properties: { name: c.name, level: c.level, score: c.score, reasons: c.reasons.map(esc).join('<br>') },
  }))
  const hazards = (data.hazards || []).map((h) => ({
    type: 'Feature', geometry: h.area, properties: { id: h.id, name: h.name || `Hazard ${h.id}`, severity: h.severity },
  }))
  const roads = (data.roads || []).map((r) => ({
    type: 'Feature', geometry: r.area, properties: { id: r.id, status: r.status, source: r.source },
  }))
  const roadDots = (data.roads || []).map((r) => pt(...ringCentre(r.area.coordinates[0]), { id: r.id, status: r.status }))
  const track = data.storm?.points || []
  const shelters = (data.shelters || []).map((s) => pt(s.lon, s.lat, {
    id: s.id, capacity: s.capacity,
    tone: s.status === 'closed' || shelterFill(s) >= 1 ? 'red' : shelterFill(s) > 0.8 ? 'amber' : 'blue',
  }))
  const sensors = (data.sensors || []).map((n) => pt(n.lon, n.lat, {
    id: n.id, name: n.name, water_cm: n.water_cm ?? '', threshold_cm: n.threshold_cm, road_status: n.road_status,
  }))
  const tasks = (data.tasks || []).map((t) => pt(t.lon, t.lat, { id: t.id, people: t.people.length, status: t.status }))
  const people = (data.people || []).map((p) => pt(p.lon, p.lat, {
    id: p.id, status: p.status, score: p.score, battery: p.battery ?? '', last: p.last_ping_at || '',
    reasons: p.reasons.map(esc).join('<br>'),
  }))
  const risk = (data.risk?.corridors || []).map((c) => ({
    type: 'Feature', geometry: c.line, properties: { id: c.id, level: c.level, blocked: Boolean(c.block_id) },
  }))
  return {
    cells: fc(cells),
    zone: fc(data.emergency?.zone ? [{ type: 'Feature', geometry: data.emergency.zone, properties: {} }] : []),
    hazards: fc(hazards),
    roads: fc(roads),
    roadDots: fc(roadDots),
    risk: fc(risk),
    track: fc(track.length > 1 ? [{ type: 'Feature', geometry: { type: 'LineString', coordinates: track.map((p) => [p.lon, p.lat]) }, properties: {} }] : []),
    trackPoints: fc(track.map((p) => pt(p.lon, p.lat, { grade: p.grade, wind_kmh: p.wind_kmh ?? '', at: p.at }))),
    shelters: fc(shelters),
    sensors: fc(sensors),
    people: fc(people),
    tasks: fc(tasks),
  }
}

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
    'tasks', 'draft', 'roadDots', 'selected'].forEach((id) => map.addSource(id, { type: 'geojson', data: fc([]) }))

  map.addLayer({ id: 'cells', type: 'fill', source: 'cells', paint: { 'fill-color': levelColor, 'fill-opacity': 0.18 } })
  map.addLayer({ id: 'cells-line', type: 'line', source: 'cells', paint: { 'line-color': levelColor, 'line-opacity': 0.3, 'line-width': 0.5 } })

  map.addLayer({
    id: 'hazards', type: 'fill', source: 'hazards',
    paint: { 'fill-color': ['interpolate', ['linear'], ['get', 'severity'], 0.2, '#FCA5A5', 0.6, '#EF4444', 1, '#B91C1C'], 'fill-opacity': 0.3 },
  })
  map.addLayer({ id: 'hazards-line', type: 'line', source: 'hazards', paint: { 'line-color': '#B91C1C', 'line-width': 1.4, 'line-opacity': 0.8 } })
  map.addLayer({ id: 'zone', type: 'line', source: 'zone', paint: { 'line-color': C.red, 'line-width': 2, 'line-dasharray': [3, 2], 'line-opacity': 0.7 } })

  map.addLayer({ id: 'roads', type: 'fill', source: 'roads', paint: { 'fill-color': roadColor, 'fill-opacity': 0.55 } })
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
    id: 'draft-point', type: 'circle', source: 'draft', filter: ['==', ['geometry-type'], 'Point'],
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
const SELECTABLE = { tasks: 'tasks', sensors: 'sensors', shelters: 'shelters', 'road-dots': 'roads', roads: 'roads', risk: 'risk', 'risk-blocked': 'risk', hazards: 'hazards' }
const CLICK_ORDER = ['tasks', 'sensors', 'shelters', 'road-dots', 'people', 'track-points', 'roads', 'risk', 'risk-blocked', 'hazards', 'cells']

// Legend groups -> the map layers they switch on/off.
export const LAYER_GROUPS = {
  grid: ['cells', 'cells-line'],
  hazards: ['hazards', 'hazards-line'],
  shelters: ['shelters'],
  tasks: ['tasks'],
  people: ['people'],
  roads: ['roads', 'road-dots'],
  risk: ['risk', 'risk-blocked', 'risk-casing'],
  storm: ['track', 'track-points'],
}

export default function MapView({ data, focus, tool, onMapClick, onSelect, selected, draft, routes, hidden = {}, onMap }) {
  const box = useRef(null)
  const map = useRef(null)
  const ready = useRef(false)
  const markers = useRef([])
  // The click handler is bound once; these refs always hold the latest props.
  const latest = useRef({})
  useEffect(() => {
    latest.current = { tool, onMapClick, onSelect }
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
      if (t) {
        click?.({ lat: e.lngLat.lat, lon: e.lngLat.lng })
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
      Object.entries(toGeoJSON(data)).forEach(([id, d]) => m.getSource(id)?.setData(d))
      m.getSource('selected')?.setData(fc(selectedPoint(selected, data)))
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
  }, [data, selected, hidden.rivers, hidden.storm, hidden.gauges])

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

  return <div ref={box} className="map" />
}
