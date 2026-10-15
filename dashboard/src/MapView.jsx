// The operations map: every live layer on one OpenStreetMap base map.
import { useEffect, useRef } from 'react'
import { LngLatBounds, Map, Marker, NavigationControl, Popup, ScaleControl } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { IMD_GRADES, LEVEL_COLORS, PERSON_COLORS, fmtIST } from './api'

const CHENNAI = [80.2, 13.0] // [lon, lat]
const CELL_HALF = 0.05 // weather grid is 0.1 degree

const BASE_STYLE = {
  version: 8,
  sources: {
    osm: {
      type: 'raster',
      tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
      tileSize: 256,
      maxzoom: 19,
      attribution: '© OpenStreetMap contributors',
    },
  },
  layers: [{ id: 'osm', type: 'raster', source: 'osm', paint: { 'raster-saturation': -0.4 } }],
}

const fc = (features) => ({ type: 'FeatureCollection', features })
const pt = (lon, lat, properties) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [lon, lat] }, properties })
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c])

function toGeoJSON(data) {
  const sev = data.severity
  const cells = (sev?.cells || []).map((c) => ({
    type: 'Feature',
    geometry: {
      type: 'Polygon',
      coordinates: [[
        [c.lon - CELL_HALF, c.lat - CELL_HALF], [c.lon + CELL_HALF, c.lat - CELL_HALF],
        [c.lon + CELL_HALF, c.lat + CELL_HALF], [c.lon - CELL_HALF, c.lat + CELL_HALF],
        [c.lon - CELL_HALF, c.lat - CELL_HALF],
      ]],
    },
    properties: { name: c.name, level: c.level, score: c.score, reasons: c.reasons.join('<br>') },
  }))
  const zoneSev = Object.fromEntries((sev?.zones || []).map((z) => [z.hazard_zone_id, z]))
  const hazards = (data.hazards || []).map((h) => ({
    type: 'Feature',
    geometry: h.area,
    properties: {
      id: h.id, name: h.name || `Hazard ${h.id}`, kind: h.kind, severity: h.severity,
      live_level: zoneSev[h.id]?.level || '', live_score: zoneSev[h.id]?.score ?? '',
      reasons: (zoneSev[h.id]?.reasons || []).join('<br>'),
    },
  }))
  const roads = (data.roads || []).map((r) => ({
    type: 'Feature', geometry: r.area, properties: { id: r.id, status: r.status, source: r.source, note: r.note },
  }))
  const track = data.storm?.points || []
  const shelters = (data.shelters || []).map((s) => pt(s.lon, s.lat, {
    id: s.id, name: s.name, capacity: s.capacity, status: s.status, pincode: s.pincode || '',
    assigned: s.assigned, checked_in: s.checked_in, hazard: s.hazard || 0,
    fill: Math.min((s.assigned + s.checked_in) / Math.max(s.capacity, 1), 1),
  }))
  const risk = (data.risk?.corridors || []).map((c) => ({
    type: 'Feature', geometry: c.line,
    properties: { id: c.id, name: c.name, level: c.level, score: c.score, blocked: Boolean(c.block_id),
      reasons: c.reasons.map(esc).join('<br>') },
  }))
  const sensors = (data.sensors || []).map((n) => pt(n.lon, n.lat, {
    id: n.id, name: n.name, water_cm: n.water_cm ?? '', threshold_cm: n.threshold_cm, road_status: n.road_status,
  }))
  const tasks = (data.tasks || []).map((t) => pt(t.lon, t.lat, {
    id: t.id, priority: t.priority, people: t.people.length, status: t.status, team: t.team || '',
    outage: t.outage_area, reasons: t.reasons.join('<br>'),
  }))
  const people = (data.people || []).map((p) => pt(p.lon, p.lat, {
    id: p.id, status: p.status, score: p.score, battery: p.battery ?? '', last: p.last_ping_at || '',
    reasons: p.reasons.join('<br>'),
  }))
  // A dot per road block so small (50 m) blocks stay visible when zoomed out.
  const roadDots = (data.roads || []).map((r) => {
    const ring = r.area.coordinates[0]
    const n = ring.length - 1 || 1
    const lon = ring.slice(0, n).reduce((a, p) => a + p[0], 0) / n
    const lat = ring.slice(0, n).reduce((a, p) => a + p[1], 0) / n
    return pt(lon, lat, { id: r.id, status: r.status, source: r.source, note: r.note })
  })
  return {
    roadDots: fc(roadDots),
    risk: fc(risk),
    tasks: fc(tasks),
    people: fc(people),
    zone: fc(data.emergency?.zone ? [{ type: 'Feature', geometry: data.emergency.zone, properties: {} }] : []),
    cells: fc(cells),
    hazards: fc(hazards),
    roads: fc(roads),
    track: fc(track.length > 1 ? [{ type: 'Feature', geometry: { type: 'LineString', coordinates: track.map((p) => [p.lon, p.lat]) }, properties: {} }] : []),
    trackPoints: fc(track.map((p) => pt(p.lon, p.lat, { grade: p.grade, wind_kmh: p.wind_kmh ?? '', at: p.at }))),
    shelters: fc(shelters),
    sensors: fc(sensors),
  }
}

function addLayers(map) {
  const src = (id) => map.addSource(id, { type: 'geojson', data: fc([]) })
  ;['cells', 'zone', 'hazards', 'roads', 'risk', 'track', 'trackPoints', 'shelters', 'sensors', 'people', 'tasks', 'draft', 'roadDots'].forEach(src)

  const levelColor = ['match', ['get', 'level'], ...Object.entries(LEVEL_COLORS).flat(), '#999']
  map.addLayer({ id: 'cells', type: 'fill', source: 'cells', paint: { 'fill-color': levelColor, 'fill-opacity': 0.28 } })
  map.addLayer({ id: 'cells-line', type: 'line', source: 'cells', paint: { 'line-color': levelColor, 'line-opacity': 0.35, 'line-width': 0.5 } })

  map.addLayer({
    id: 'hazards', type: 'fill', source: 'hazards',
    paint: { 'fill-color': ['interpolate', ['linear'], ['get', 'severity'], 0.5, '#f4a259', 0.9, '#b5172b'], 'fill-opacity': 0.4 },
  })
  map.addLayer({ id: 'hazards-line', type: 'line', source: 'hazards', paint: { 'line-color': '#7a0e1c', 'line-width': 1.5 } })
  map.addLayer({ id: 'zone', type: 'line', source: 'zone', paint: { 'line-color': '#d7263d', 'line-width': 2.5, 'line-dasharray': [3, 2] } })

  map.addLayer({
    id: 'roads', type: 'fill', source: 'roads',
    paint: { 'fill-color': ['match', ['get', 'status'], 'flooded', '#1565c0', 'risky', '#f9a825', '#000'], 'fill-opacity': 0.75 },
  })

  // AI road flood risk: coloured road lines (dashed once the road is blocked for routing).
  map.addLayer({
    id: 'risk-casing', type: 'line', source: 'risk', layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': '#fff', 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 5, 15, 12], 'line-opacity': 0.9 },
  })
  const riskWidth = ['interpolate', ['linear'], ['zoom'], 10, 3, 15, 8]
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
    paint: {
      'circle-radius': 5, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5,
      'circle-color': ['match', ['get', 'status'], 'flooded', '#1565c0', 'risky', '#f9a825', '#000'],
    },
  })
  map.addLayer({ id: 'track', type: 'line', source: 'track', paint: { 'line-color': '#5b2a86', 'line-width': 3 } })
  map.addLayer({
    id: 'track-points', type: 'circle', source: 'trackPoints',
    paint: { 'circle-radius': 3.5, 'circle-color': '#fff', 'circle-stroke-color': '#5b2a86', 'circle-stroke-width': 2 },
  })

  map.addLayer({
    id: 'shelters', type: 'circle', source: 'shelters',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['get', 'capacity'], 250, 6, 800, 11],
      'circle-color': ['case', ['==', ['get', 'status'], 'closed'], '#777',
        ['interpolate', ['linear'], ['get', 'fill'], 0, '#1e88e5', 0.8, '#fb8c00', 1, '#c62828']],
      'circle-stroke-color': '#fff', 'circle-stroke-width': 2,
    },
  })
  map.addLayer({
    id: 'people', type: 'circle', source: 'people',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 2, 15, 5],
      'circle-color': ['match', ['get', 'status'], ...Object.entries(PERSON_COLORS).flat(), '#999'],
      'circle-opacity': 0.85,
    },
  })
  map.addLayer({
    id: 'tasks', type: 'circle', source: 'tasks',
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['get', 'people'], 1, 9, 20, 20],
      'circle-color': ['match', ['get', 'status'], 'open', '#d7263d', 'assigned', '#7b1fa2', 'en_route', '#3949ab', '#555'],
      'circle-opacity': 0.12,
      'circle-stroke-color': ['match', ['get', 'status'], 'open', '#d7263d', 'assigned', '#7b1fa2', 'en_route', '#3949ab', '#555'],
      'circle-stroke-width': 2,
    },
  })
  map.addLayer({
    id: 'draft-fill', type: 'fill', source: 'draft', filter: ['==', ['geometry-type'], 'Polygon'],
    paint: { 'fill-color': '#d7263d', 'fill-opacity': 0.08 },
  })
  map.addLayer({
    id: 'draft-line', type: 'line', source: 'draft', filter: ['==', ['geometry-type'], 'Polygon'],
    paint: { 'line-color': '#d7263d', 'line-width': 2, 'line-dasharray': [1, 1] },
  })
  map.addLayer({
    id: 'draft-path', type: 'line', source: 'draft', filter: ['==', ['geometry-type'], 'LineString'],
    paint: { 'line-color': '#d7263d', 'line-width': 2, 'line-dasharray': [1, 1] },
  })
  map.addLayer({
    id: 'draft-point', type: 'circle', source: 'draft', filter: ['==', ['geometry-type'], 'Point'],
    paint: { 'circle-radius': 8, 'circle-color': '#fff', 'circle-stroke-color': '#1d2433', 'circle-stroke-width': 3 },
  })
  map.addLayer({
    id: 'sensors', type: 'circle', source: 'sensors',
    paint: {
      'circle-radius': 7, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2,
      'circle-color': ['match', ['get', 'road_status'], 'flooded', '#1565c0', '#00897b'],
    },
  })
}

const POPUPS = {
  shelters: (p) => `<b>${esc(p.name)}</b><br>${p.status === 'closed' ? '<b style="color:#c62828">CLOSED</b><br>' : ''}
    Capacity ${p.capacity} · assigned ${p.assigned} · checked in ${p.checked_in}<br>Pincode ${esc(p.pincode)}
    ${p.hazard >= 0.4 ? '<br><b style="color:#ec7a1c">⚠ inside a hazard zone: last resort only</b>' : ''}`,
  risk: (p) => `<b>${esc(p.name)}</b><br>AI road flood risk <b style="color:${LEVEL_COLORS[p.level]}">${p.level}</b> (${Math.round(p.score * 100)}%)
    <br><small>${p.reasons || 'no warning signs'}</small><br>
    ${p.blocked ? '<b>✓ blocked for routing</b>' : `<button class="popup-btn" data-block-risk="${esc(p.id)}">⛔ Block this road</button>`}`,
  hazards: (p) => `<b>${esc(p.name)}</b><br>${esc(p.kind)} zone, official severity ${Math.round(p.severity * 100)}%
    ${p.live_level ? `<br>Live conditions: <b>${p.live_level}</b> (${p.live_score})<br><small>${p.reasons}</small>` : ''}`,
  cells: (p) => `<b>${esc(p.name)}</b><br>Severity <b>${p.level}</b> (${p.score})<br><small>${p.reasons || 'no warning signs'}</small>`,
  'road-dots': (p) => POPUPS.roads(p),
  'risk-blocked': (p) => POPUPS.risk(p),
  roads: (p) => `<b>Road ${esc(p.status)}</b> (${esc(p.source)})<br>${esc(p.note)}`,
  sensors: (p) => `<b>Sensor ${esc(p.id)}</b> ${esc(p.name)}<br>Water ${p.water_cm === '' ? '-' : p.water_cm + ' cm'} (threshold ${p.threshold_cm} cm)<br>Road: ${esc(p.road_status)}`,
  tasks: (p) => `<b>Rescue task #${p.id}</b> · ${p.people} people · priority ${p.priority}<br>
    Status: <b>${esc(p.status)}</b>${p.team ? ' · ' + esc(p.team) : ''}${p.outage ? '<br>⚠ likely network outage area' : ''}<br><small>${p.reasons}</small>`,
  people: (p) => `<b>Person #${p.id}</b> · <b>${p.status}</b> (score ${p.score})<br>Battery ${p.battery === '' ? '-' : p.battery + '%'} · last ping ${fmtIST(p.last)}<br><small>${p.reasons}</small>`,
  'track-points': (p) => `<b>${esc(IMD_GRADES[p.grade] || p.grade || 'Low')}</b><br>${p.wind_kmh} km/h<br>${fmtIST(p.at)}`,
}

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

export default function MapView({ data, focus, tool, onMapClick, onSelect, onBlockRisk, draft, hidden = {} }) {
  const box = useRef(null)
  const map = useRef(null)
  const ready = useRef(false)
  const markers = useRef([])
  // The click handler is bound once; these refs always hold the latest props.
  const toolRef = useRef(tool)
  const clickRef = useRef(onMapClick)
  const selectRef = useRef(onSelect)
  const blockRef = useRef(onBlockRisk)
  toolRef.current = tool
  clickRef.current = onMapClick
  selectRef.current = onSelect
  blockRef.current = onBlockRisk

  useEffect(() => {
    const m = new Map({ container: box.current, style: BASE_STYLE, center: CHENNAI, zoom: 10 })
    m.addControl(new NavigationControl(), 'top-right')
    m.addControl(new ScaleControl({ unit: 'metric' }), 'bottom-left')
    m.on('load', () => {
      addLayers(m)
      ready.current = true
      m.fire('suraksha:data')
    })
    // Click priority: the most specific thing under the cursor wins.
    const order = ['tasks', 'sensors', 'shelters', 'road-dots', 'people', 'track-points', 'roads', 'risk', 'risk-blocked', 'hazards', 'cells']
    m.on('click', (e) => {
      if (!ready.current) return
      if (toolRef.current) {
        clickRef.current?.({ lat: e.lngLat.lat, lon: e.lngLat.lng })
        return
      }
      const hit = m.queryRenderedFeatures(e.point, { layers: order })
      const f = order.map((l) => hit.find((h) => h.layer.id === l)).find(Boolean)
      if (!f) return
      const popup = new Popup({ maxWidth: '320px' }).setLngLat(e.lngLat).setHTML(POPUPS[f.layer.id](f.properties)).addTo(m)
      popup.getElement().querySelector('[data-block-risk]')?.addEventListener('click', (ev) => {
        ev.currentTarget.disabled = true
        ev.currentTarget.textContent = 'Blocking…'
        Promise.resolve(blockRef.current?.(f.properties.id)).finally(() => popup.remove())
      })
      const layer = { 'road-dots': 'roads', 'risk-blocked': 'risk' }[f.layer.id] || f.layer.id
      selectRef.current?.({ layer, props: f.properties })
    })
    order.forEach((l) => {
      m.on('mouseenter', l, () => (m.getCanvas().style.cursor = 'pointer'))
      m.on('mouseleave', l, () => (m.getCanvas().style.cursor = ''))
    })
    map.current = m
    if (import.meta.env.DEV) window.__map = m // handy for debugging in the browser console
    return () => m.remove()
  }, [])

  // Push new data into the map sources; HTML markers for the storm and rivers.
  useEffect(() => {
    const m = map.current
    if (!m) return
    const apply = () => {
      if (!ready.current) return
      const g = toGeoJSON(data)
      Object.entries(g).forEach(([id, d]) => m.getSource(id)?.setData(d))

      markers.current.forEach((mk) => mk.remove())
      markers.current = []
      const latest = data.storm?.latest
      if (latest) {
        const el = document.createElement('div')
        el.className = 'storm-marker'
        el.innerHTML = `<div class="storm-eye">🌀</div><div class="storm-label">${esc(latest.grade || '')} ${latest.wind_kmh ?? ''} km/h</div>`
        markers.current.push(new Marker({ element: el }).setLngLat([latest.lon, latest.lat]).addTo(m))
      }
      for (const r of data.rivers?.rivers || []) {
        const el = document.createElement('div')
        const x = r.times_normal ?? 0
        el.className = 'river-marker' + (x >= 10 ? ' danger' : x >= 3 ? ' warn' : '')
        el.title = `${r.name}: ${r.discharge_m3s ?? '-'} m³/s (normal ${r.normal_m3s})`
        el.textContent = `${r.name.split(' ')[0]} ${r.times_normal ?? '-'}×`
        markers.current.push(new Marker({ element: el }).setLngLat([r.lon, r.lat]).addTo(m))
      }
    }
    apply()
    m.on('suraksha:data', apply)
    return () => m.off('suraksha:data', apply)
  }, [data])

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

  // Drafts: the rectangle / point being placed with a map tool.
  useEffect(() => {
    const m = map.current
    const apply = () => ready.current && m.getSource('draft')?.setData(fc(draft || []))
    apply()
    m.getCanvas().style.cursor = tool ? 'crosshair' : ''
    m.on('suraksha:data', apply)
    return () => m.off('suraksha:data', apply)
  }, [draft, tool])

  // Sidebar buttons can ask the map to show the city or the whole storm track.
  useEffect(() => {
    const m = map.current
    if (!m || !focus) return
    if (focus.kind === 'storm' && data.storm?.points?.length) {
      const b = new LngLatBounds()
      data.storm.points.forEach((p) => b.extend([p.lon, p.lat]))
      b.extend(CHENNAI)
      m.fitBounds(b, { padding: 60, duration: 1200 })
    } else if (focus.kind === 'city') {
      m.flyTo({ center: CHENNAI, zoom: 10, duration: 1200 })
    } else if (focus.kind === 'point') {
      m.flyTo({ center: [focus.lon, focus.lat], zoom: 13, duration: 1200 })
    }
  }, [focus]) // eslint-disable-line react-hooks/exhaustive-deps

  return <div ref={box} className="map" />
}
