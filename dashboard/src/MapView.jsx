// The operations map: every live layer on one OpenStreetMap base map.
import { useEffect, useRef } from 'react'
import { LngLatBounds, Map, Marker, NavigationControl, Popup, ScaleControl } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { IMD_GRADES, LEVEL_COLORS, fmtIST } from './api'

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
    type: 'Feature', geometry: r.area, properties: { status: r.status, source: r.source, note: r.note },
  }))
  const track = data.storm?.points || []
  const shelters = (data.shelters || []).map((s) => pt(s.lon, s.lat, {
    id: s.id, name: s.name, capacity: s.capacity, status: s.status, pincode: s.pincode || '',
    assigned: s.assigned, checked_in: s.checked_in,
    fill: Math.min((s.assigned + s.checked_in) / Math.max(s.capacity, 1), 1),
  }))
  const sensors = (data.sensors || []).map((n) => pt(n.lon, n.lat, {
    id: n.id, name: n.name, water_cm: n.water_cm ?? '', threshold_cm: n.threshold_cm, road_status: n.road_status,
  }))
  return {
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
  ;['cells', 'zone', 'hazards', 'roads', 'track', 'trackPoints', 'shelters', 'sensors'].forEach(src)

  const levelColor = ['match', ['get', 'level'], ...Object.entries(LEVEL_COLORS).flat(), '#999']
  map.addLayer({ id: 'cells', type: 'fill', source: 'cells', paint: { 'fill-color': levelColor, 'fill-opacity': 0.22 } })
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
    id: 'sensors', type: 'circle', source: 'sensors',
    paint: {
      'circle-radius': 7, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2,
      'circle-color': ['match', ['get', 'road_status'], 'flooded', '#1565c0', '#00897b'],
    },
  })
}

const POPUPS = {
  shelters: (p) => `<b>${esc(p.name)}</b><br>${p.status === 'closed' ? '<b style="color:#c62828">CLOSED</b><br>' : ''}
    Capacity ${p.capacity} · assigned ${p.assigned} · checked in ${p.checked_in}<br>Pincode ${esc(p.pincode)}`,
  hazards: (p) => `<b>${esc(p.name)}</b><br>${esc(p.kind)} zone, official severity ${Math.round(p.severity * 100)}%
    ${p.live_level ? `<br>Live conditions: <b>${p.live_level}</b> (${p.live_score})<br><small>${p.reasons}</small>` : ''}`,
  cells: (p) => `<b>${esc(p.name)}</b><br>Severity <b>${p.level}</b> (${p.score})<br><small>${p.reasons || 'no warning signs'}</small>`,
  roads: (p) => `<b>Road ${esc(p.status)}</b> (${esc(p.source)})<br>${esc(p.note)}`,
  sensors: (p) => `<b>Sensor ${esc(p.id)}</b> ${esc(p.name)}<br>Water ${p.water_cm === '' ? '-' : p.water_cm + ' cm'} (threshold ${p.threshold_cm} cm)<br>Road: ${esc(p.road_status)}`,
  'track-points': (p) => `<b>${esc(IMD_GRADES[p.grade] || p.grade || 'Low')}</b><br>${p.wind_kmh} km/h<br>${fmtIST(p.at)}`,
}

export default function MapView({ data, focus }) {
  const box = useRef(null)
  const map = useRef(null)
  const ready = useRef(false)
  const markers = useRef([])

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
    const order = ['sensors', 'shelters', 'track-points', 'roads', 'hazards', 'cells']
    m.on('click', (e) => {
      if (!ready.current) return
      const hit = m.queryRenderedFeatures(e.point, { layers: order })
      const f = order.map((l) => hit.find((h) => h.layer.id === l)).find(Boolean)
      if (f) new Popup({ maxWidth: '320px' }).setLngLat(e.lngLat).setHTML(POPUPS[f.layer.id](f.properties)).addTo(m)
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
