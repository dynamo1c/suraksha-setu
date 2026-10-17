// Zone 2 (top): the floating tool rail and the form for the active tool.
import { useEffect, useState } from 'react'
import { C, api } from './api'
import { areaKm2, bufferLine, ringOf } from './geo'
import { ErrorLine, Icon, Level, useAction } from './ui'

const pointF = (p, props = {}) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [p.lon, p.lat] }, properties: props })
const levelOf = (s) => (s >= 0.6 ? 'SEVERE' : s >= 0.4 ? 'HIGH' : s >= 0.2 ? 'MODERATE' : 'LOW')
const km = (m) => (m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m)} m`)
const mins = (s) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : `${Math.max(Math.round(s / 60), 1)} min`)


/**
 * Click-on-map tools. `tool` is null (inspect) or one of:
 *   'road'      each click marks a blocked / flooded / risky circle
 *   'shelter'   click places a new shelter, then fill in the form
 *   'hazard'    each click adds a corner of a hazard-zone polygon
 *   'route'     click A then B: live foot + car safe routes between them
 *   'emergency' two clicks = opposite corners of the emergency zone
 */
export function useMapTools(refresh) {
  const [tool, setToolState] = useState(null)
  const [road, setRoad] = useState({ status: 'flooded', cause: 'flooding', radius_m: 50, note: '' })
  const [roadMode, setRoadMode] = useState('road')    // road (click a road) | stretch (A..B along a road) | circle
  const [picked, setPicked] = useState(null)          // { edge_id, name, road_class, coords: [[lon, lat]...] }
  const [roadMsg, setRoadMsg] = useState(null)
  const [points, setPoints] = useState([])           // shelter spot, hazard corners, emergency corners, route A/B
  const [routes, setRoutes] = useState(null)         // { foot, car } results of the route test
  // Shape editor (hazard zones and the emergency boundary)
  const [drawMode, setDrawMode] = useState('corners')  // corners | freehand | corridor (a line with a width)
  const [width, setWidth] = useState(200)               // corridor width, metres
  const [editZone, setEditZone] = useState(null)        // hazard zone being reshaped
  const [editBoundary, setEditBoundary] = useState(null) // emergency whose boundary is being reshaped
  const [facility, setFacility] = useState(null)        // directory building clicked in "Add shelter" mode
  const action = useAction(refresh)

  const setTool = (t) => {
    setToolState((cur) => (cur === t ? null : t))
    setPoints([])
    setPicked(null)
    setRoadMsg(null)
    setEditZone(null)
    setEditBoundary(null)
    if (t !== 'route') setRoutes(null)
  }

  // Escape returns to inspect mode.
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && setTool(null)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const runRoutes = async (a, b) => {
    const q = `from_lat=${a.lat}&from_lon=${a.lon}&to_lat=${b.lat}&to_lon=${b.lon}`
    const one = (profile) => api('GET', `/api/route?${q}&profile=${profile}`).then((r) => ({ ok: true, ...r }))
      .catch((e) => ({ ok: false, error: e.message }))
    setRoutes({ loading: true })
    const [foot, car] = await Promise.all([one('foot'), one('car')])
    setRoutes({ foot, car })
  }

  const onMapClick = (p) => {
    if (tool === 'road') {
      setRoadMsg(null)
      if (roadMode === 'road') {
        if (p.road) setPicked(p.road)
        else setRoadMsg('No road there. Zoom in until the grey road lines appear, then click a road.')
      } else if (roadMode === 'stretch') {
        setPoints((c) => (c.length >= 2 ? [p] : [...c, p]))
      } else {
        action.run(() => api('POST', '/api/roads', { lat: p.lat, lon: p.lon, radius_m: road.radius_m, status: road.status,
          cause: road.cause, note: road.note, source: 'report' }))
      }
    } else if (tool === 'shelter') {
      setPoints([p])
      setFacility(p.facility || null)
    } else if (tool === 'emergency' || tool === 'hazard') {
      if (drawMode !== 'freehand') setPoints((v) => [...v, p])
    } else if (tool === 'route') {
      if (points.length === 1) {
        setPoints([points[0], p])
        runRoutes(points[0], p)
      } else {
        setPoints([p])
        setRoutes(null)
      }
    }
  }

  const shaping = tool === 'hazard' || tool === 'emergency'
  // The polygon being drawn: the corners themselves, or a buffer around a corridor's centre line.
  const ring = !shaping ? [] : drawMode === 'corridor' ? (points.length >= 2 ? bufferLine(points, width / 2) : []) : points
  const draft = points.map((p, i) => pointF(p, { i, kind: 'v' }))
  if (shaping) {
    const closed = drawMode !== 'corridor'
    const n = points.length
    for (let i = 0; i < (closed && n >= 3 ? n : n - 1); i++) {      // mid-points: drag one to add a corner
      const a = points[i], b = points[(i + 1) % n]
      draft.push(pointF({ lat: (a.lat + b.lat) / 2, lon: (a.lon + b.lon) / 2 }, { i, kind: 'mid' }))
    }
    if (ring.length >= 3) {
      draft.push({ type: 'Feature', geometry: { type: 'Polygon', coordinates: [[...ring, ring[0]].map((v) => [v.lon, v.lat])] }, properties: {} })
    } else if (n === 2 || (drawMode === 'corridor' && n >= 2)) {
      draft.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: points.map((v) => [v.lon, v.lat]) }, properties: {} })
    }
  }
  // What MapView needs to let officials drag / insert / delete corners and draw freehand.
  const editor = shaping ? {
    freehand: drawMode === 'freehand',
    move: (i, p) => setPoints((v) => v.map((x, k) => (k === i ? p : x))),
    insert: (i, p) => setPoints((v) => [...v.slice(0, i + 1), p, ...v.slice(i + 1)]),
    remove: (i) => setPoints((v) => v.filter((_, k) => k !== i)),
    stroke: (pts) => setPoints(pts),
  } : null
  const startEdit = (zone) => {
    setToolState('hazard'); setDrawMode('corners'); setEditBoundary(null)
    setEditZone(zone); setPoints(ringOf(zone.area))
  }
  const startBoundaryEdit = (em) => {
    setToolState('emergency'); setDrawMode('corners'); setEditZone(null)
    setEditBoundary(em); setPoints(ringOf(em.zone))
  }
  const routeLines = ['car', 'foot'].flatMap((profile) => {
    const r = routes?.[profile]
    return r?.ok ? [{ type: 'Feature', properties: { profile }, geometry: { type: 'LineString', coordinates: r.points.map(([lat, lon]) => [lon, lat]) } }] : []
  })

  return { tool, setTool, onMapClick, draft, road, setRoad, points, setPoints, routes, setRoutes, routeLines, action,
    drawMode, setDrawMode: (d) => { setDrawMode(d); if (d === 'freehand' || drawMode === 'corridor' || d === 'corridor') setPoints([]) },
    width, setWidth, ring, editor, editZone, editBoundary, startEdit, startBoundaryEdit, facility, setFacility,
    roadMode, setRoadMode: (mode) => { setRoadMode(mode); setPicked(null); setPoints([]); setRoadMsg(null) },
    picked, setPicked, roadMsg, setRoadMsg }
}

const TOOLS = [
  [null, 'inspect', 'Inspect'],
  ['road', 'block', 'Mark road'],
  ['shelter', 'shelter', 'Add shelter'],
  ['hazard', 'hazard', 'Draw hazard'],
  ['route', 'route', 'Test safe route'],
]

export function ToolRail({ t, emergency }) {
  return (
    <div className="float toolrail" role="toolbar" aria-label="Map tools">
      {TOOLS.map(([key, icon, label]) => {
        const disabled = key === 'hazard' && !emergency
        return (
          <button key={label} className={`tool ${t.tool === key ? 'on' : ''}`} disabled={disabled}
                  title={disabled ? 'Declare an emergency first' : label} onClick={() => (key ? t.setTool(key) : t.setTool(null))}>
            <Icon name={icon} size={16} />{label}
          </button>
        )
      })}
      <div className="tool-sep" />
      <div className="tool-hint">Esc returns to Inspect</div>
    </div>
  )
}

const CAUSES = [['flooding', 'Flooding'], ['landslide', 'Landslide'], ['tree_fall', 'Fallen trees'], ['bridge_down', 'Bridge damaged'],
  ['debris', 'Debris'], ['accident', 'Accident'], ['other', 'Other']]
const lenM = (coords) => coords.slice(1).reduce((a, c, i) => {
  const [lon1, lat1] = coords[i], [lon2, lat2] = c
  const k = Math.cos(((lat1 + lat2) / 2) * Math.PI / 180)
  return a + Math.hypot((lon2 - lon1) * 111320 * k, (lat2 - lat1) * 111320)
}, 0)

function RoadForm({ t }) {
  const status = t.road.status === 'risky' ? 'risky' : t.road.status
  const block = (body) => t.action.run(async () => {
    const r = await api('POST', body.from_lat !== undefined ? '/api/roads/stretch' : '/api/roads', body)
    t.setPicked(null)
    t.setPoints([])
    t.setRoadMsg(`${r.road_name || 'Road'} marked ${status}${r.length_m ? ` (${km(r.length_m)})` : ''}. Rerouting everyone who was using it…`)
  })
  const common = { status, cause: t.road.cause, note: t.road.note }
  return (
    <>
      <h4>Mark road</h4>
      <div className="seg">
        {[['road', 'Click a road'], ['stretch', 'Stretch A → B'], ['circle', 'Area (report)']].map(([k, label]) => (
          <button key={k} className={t.roadMode === k ? 'on' : ''} onClick={() => t.setRoadMode(k)}>{label}</button>
        ))}
      </div>
      <p>{t.roadMode === 'road' ? 'Click the road itself: only that stretch, junction to junction, is closed. Crossing roads stay open.'
        : t.roadMode === 'stretch' ? 'Click where the closure starts and where it ends on the same road; the block follows the road.'
          : 'For a report without an exact road: closes everything within the radius.'}</p>
      <div className="seg">
        {['flooded', 'blocked', 'risky'].map((s) => (
          <button key={s} className={t.road.status === s ? 'on' : ''} onClick={() => t.setRoad({ ...t.road, status: s })}>{s}</button>
        ))}
      </div>
      <label className="field">Cause
        <select className="input" value={t.road.cause} onChange={(e) => t.setRoad({ ...t.road, cause: e.target.value })}>
          {CAUSES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
      </label>
      {t.roadMode === 'circle' && (
        <label className="field">Radius
          <select className="input" value={t.road.radius_m} onChange={(e) => t.setRoad({ ...t.road, radius_m: Number(e.target.value) })}>
            {[30, 50, 100, 200, 400].map((r) => <option key={r} value={r}>{r} m</option>)}
          </select>
        </label>
      )}
      <label className="field">Note
        <input className="input" value={t.road.note} placeholder="e.g. survivor report: waist-deep water"
               onChange={(e) => t.setRoad({ ...t.road, note: e.target.value })} />
      </label>
      {t.roadMode === 'road' && t.picked && (
        <div className="route-line">
          <span style={{ flex: 1 }}><b>{t.picked.name || 'Unnamed road'}</b><br />
            <span className="muted small">{t.picked.road_class || 'road'} · {km(lenM(t.picked.coords))} stretch</span></span>
          <button className="btn danger sm" disabled={t.action.busy}
                  onClick={() => block({ ...common, line: t.picked.coords.map(([lon, lat]) => [lat, lon]), road_name: t.picked.name || null,
                    edge_id: t.picked.edge_id, source: 'official' })}>Mark {status}</button>
        </div>
      )}
      {t.roadMode === 'stretch' && (
        <div className="route-line">
          <span style={{ flex: 1 }}>{t.points.length === 0 ? 'Click the start of the closure.' : t.points.length === 1 ? 'Now click its end.' : 'Ready.'}</span>
          <button className="btn danger sm" disabled={t.action.busy || t.points.length < 2}
                  onClick={() => block({ ...common, from_lat: t.points[0].lat, from_lon: t.points[0].lon, to_lat: t.points[1].lat, to_lon: t.points[1].lon })}>
            Mark {status}
          </button>
        </div>
      )}
      {t.roadMsg && <p className="small" style={{ color: 'var(--ink-2)' }}>{t.roadMsg}</p>}
    </>
  )
}

function ShelterForm({ t }) {
  const [f, setF] = useState({ name: '', capacity: 300, pincode: '' })
  const at = t.points[0]
  const b = t.facility
  if (b) {
    const hospital = b.kind === 'hospital' || b.kind === 'clinic'
    const activate = () => t.action.run(async () => {
      const r = await api('POST', '/api/facilities/activate', { ids: [b.id], skip_hazard: false })
      if (!r.activated && !r.reopened) throw new Error('Not opened: this building is already an open shelter.')
      t.setPoints([])
      t.setFacility(null)
    })
    return (
      <>
        <h4>Open this building as a shelter</h4>
        <div className="route-line">
          <span style={{ flex: 1 }}><b>{b.name || 'Unnamed building'}</b><br />
            <span className="muted small">{b.kind.replace('_', ' ')} · {b.capacity ? `${b.capacity.toLocaleString('en-IN')} people (est.)` : 'capacity unknown'}{b.pincode ? ` · ${b.pincode}` : ''}</span></span>
        </div>
        {b.capacity_basis && <p className="muted small">Capacity: {b.capacity_basis}. Correct it later in the shelter card.</p>}
        {b.hazard >= 0.4 && <div className="warn-line">Inside a HIGH/SEVERE hazard zone: only used when no safe shelter has room.</div>}
        {hospital ? <p className="small">Hospitals are kept for patients and are never used as shelters. Pick a school, hall or college.</p>
          : b.shelter_id ? <p className="small">Already a shelter ({b.shelter_status}).</p> : (
          <button className="btn primary" disabled={t.action.busy} onClick={activate}>Open as shelter</button>
        )}
        <button className="link" onClick={() => t.setFacility(null)}>Place a new shelter here instead</button>
      </>
    )
  }
  const save = () => t.action.run(async () => {
    await api('POST', '/api/shelters', { name: f.name, lat: at.lat, lon: at.lon, capacity: Number(f.capacity), pincode: f.pincode || null, address: f.name })
    t.setPoints([])
    setF({ name: '', capacity: 300, pincode: '' })
  })
  return (
    <>
      <h4>Add shelter</h4>
      {!at ? <p>Hover the grey / green buildings to see what they are and click one to open it as a shelter, or click anywhere to place a new one.</p> : (
        <>
          <label className="field">Name<input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
          <div className="row">
            <label className="field" style={{ flex: 1 }}>Capacity<input className="input" type="number" min="1" value={f.capacity} onChange={(e) => setF({ ...f, capacity: e.target.value })} /></label>
            <label className="field" style={{ flex: 1 }}>Pincode<input className="input" value={f.pincode} maxLength={6} onChange={(e) => setF({ ...f, pincode: e.target.value.replace(/\D/g, '') })} /></label>
          </div>
          <button className="btn primary" disabled={t.action.busy || !f.name || !(f.capacity > 0)} onClick={save}>Save shelter</button>
        </>
      )}
    </>
  )
}

/** Corners / freehand / corridor switch + hints, shared by hazard zones and the emergency boundary. */
function ShapeTools({ t, what }) {
  const n = t.points.length
  return (
    <>
      <div className="seg">
        {[['corners', 'Corners'], ['freehand', 'Freehand'], ['corridor', 'Along a line']].map(([k, label]) => (
          <button key={k} className={t.drawMode === k ? 'on' : ''} onClick={() => t.setDrawMode(k)}>{label}</button>
        ))}
      </div>
      <p>{t.drawMode === 'freehand' ? `Hold the mouse down and trace the ${what} outline; release to finish. Then fine-tune the corners.`
        : t.drawMode === 'corridor' ? 'Click along the river, canal or coast; the zone is that line with the width below.'
          : n < 3 ? `Click corner ${n + 1} (at least 3).` : 'Drag a corner to move it, drag a small midpoint to add one, right-click a corner to delete it.'}</p>
      {t.drawMode === 'corridor' && (
        <label className="field"><span className="row">Width <b className="num">{t.width} m</b></span>
          <input type="range" min="20" max="2000" step="10" value={t.width} onChange={(e) => t.setWidth(Number(e.target.value))} />
        </label>
      )}
      {n > 0 && (
        <div className="row">
          <button className="btn sm" onClick={() => t.setPoints(t.points.slice(0, -1))}>Undo point</button>
          <button className="btn sm" onClick={() => t.setPoints([])}>Clear</button>
          {t.ring.length >= 3 && <span className="muted small num">{areaKm2(t.ring).toFixed(2)} km² · {t.ring.length} corners</span>}
        </div>
      )}
    </>
  )
}

function useImpact(t, on) {
  const [impact, setImpact] = useState(null)
  const key = on && t.ring.length >= 3 ? JSON.stringify(t.ring.map((v) => [v.lat.toFixed(5), v.lon.toFixed(5)])) : ''
  useEffect(() => {
    if (!key) { setImpact(null); return undefined }
    const timer = setTimeout(() => api('POST', '/api/hazards/preview', { area: JSON.parse(key).map(([a, b]) => [Number(a), Number(b)]) })
      .then(setImpact).catch(() => setImpact(null)), 500)
    return () => clearTimeout(timer)
  }, [key])
  return impact
}

function HazardForm({ t }) {
  const z = t.editZone
  const [f, setF] = useState(() => (z ? { name: z.name, kind: z.kind, severity: z.severity, blocks: z.blocks_routes }
    : { name: '', kind: 'flood', severity: 0.8, blocks: false }))
  const ok = t.ring.length >= 3
  const impact = useImpact(t, true)
  const save = () => t.action.run(async () => {
    const area = t.ring.map((v) => [v.lat, v.lon])
    if (z) await api('PATCH', `/api/hazards/${z.id}`, { name: f.name, severity: Number(f.severity), area, blocks_routes: f.blocks })
    else await api('POST', '/api/hazards', { name: f.name, kind: f.kind, severity: Number(f.severity), source: 'official', area, blocks_routes: f.blocks })
    t.setTool(null)
  })
  return (
    <>
      <h4>{z ? `Reshape: ${z.name}` : 'Draw hazard zone'}</h4>
      <ShapeTools t={t} what="zone" />
      {ok && (
        <>
          <label className="field">Name<input className="input" value={f.name} placeholder="e.g. Ashok Nagar canal overflow" onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
          <div className="seg">
            {['flood', 'surge', 'landslide', 'wind'].map((k) => <button key={k} className={f.kind === k ? 'on' : ''} onClick={() => setF({ ...f, kind: k })}>{k}</button>)}
          </div>
          <label className="field">
            <span className="row">Severity <b className="num">{Math.round(f.severity * 100)}%</b> <Level level={levelOf(f.severity)} /></span>
            <input type="range" min="0.1" max="1" step="0.05" value={f.severity} onChange={(e) => setF({ ...f, severity: Number(e.target.value) })} />
          </label>
          <label className="row small" style={{ gap: 8 }}>
            <input type="checkbox" checked={f.blocks} onChange={(e) => setF({ ...f, blocks: e.target.checked })} />
            <span><b>Block routes through this zone</b> (impassable). Off: the zone only marks shelters unsafe and raises rescue priority.</span>
          </label>
          {impact && (
            <div className={f.blocks && impact.households ? 'warn-line' : 'route-line'}>
              <span>{f.blocks ? 'Switching this on re-routes' : 'Assigned routes crossing it:'} <b>{impact.households}</b> household{impact.households === 1 ? '' : 's'}
                {' '}(<b>{impact.people}</b> people){impact.shelters_inside.length ? <> · <b>{impact.shelters_inside.length}</b> open shelter{impact.shelters_inside.length === 1 ? '' : 's'} inside</> : ''}</span>
            </div>
          )}
          <button className="btn primary" disabled={t.action.busy || !f.name} onClick={save}>{z ? 'Save shape' : 'Save hazard zone'}</button>
        </>
      )}
    </>
  )
}

function RouteLine({ color, label, r, dashed }) {
  return (
    <div className="route-line">
      <i style={{ background: dashed ? `repeating-linear-gradient(90deg, ${color} 0 5px, transparent 5px 8px)` : color }} />
      <span style={{ flex: 1 }}>{label}</span>
      {r.ok ? <span><b>{km(r.distance_m)}</b> · <span className="num">{mins(r.time_s)}</span>{r.fallback ? ' · straight line' : ''}</span>
        : <span className="error-line" style={{ margin: 0 }}>{r.error}</span>}
    </div>
  )
}

function RouteForm({ t, blockedCount }) {
  const r = t.routes
  return (
    <>
      <h4>Test safe route {r && <button className="link" onClick={() => { t.setRoutes(null); t.setPoints([]) }}>Clear route</button>}</h4>
      <p>{t.points.length === 0 ? 'Click the start point (A).' : t.points.length === 1 ? 'Now click the destination (B).' :
        `Routes avoid all ${blockedCount} blocked / flooded road${blockedCount === 1 ? '' : 's'} right now. Click again to start a new route.`}</p>
      {r?.loading && <p className="muted">Routing…</p>}
      {r?.foot && (
        <div className="route-result">
          <RouteLine color={C.teal} label="On foot" r={r.foot} dashed />
          <RouteLine color={C.violet} label="By car / boat team" r={r.car} />
        </div>
      )}
    </>
  )
}

function DeclareForm({ t }) {
  const em = t.editBoundary
  const [name, setName] = useState('Cyclone - Chennai')
  const [kind, setKind] = useState('cyclone')
  const ok = t.ring.length >= 3
  const save = () => t.action.run(async () => {
    const zone = t.ring.map((v) => [v.lat, v.lon])
    if (em) await api('PATCH', `/api/emergencies/${em.id}`, { zone })
    else await api('POST', '/api/emergencies', { name, kind, zone })
    t.setTool(null)
  })
  return (
    <>
      <h4>{em ? 'Redraw emergency boundary' : 'Declare emergency: draw its boundary'}</h4>
      <ShapeTools t={t} what="boundary" />
      {ok && (
        <>
          <p>Location tracking runs only inside this boundary, only while the emergency is active. After declaring, the shelters and
            hospitals inside it are listed under Shelters → Plan.</p>
          {!em && (
            <>
              <label className="field">Name<input className="input" value={name} onChange={(e) => setName(e.target.value)} /></label>
              <div className="seg">{['cyclone', 'flood'].map((k) => <button key={k} className={kind === k ? 'on' : ''} onClick={() => setKind(k)}>{k}</button>)}</div>
            </>
          )}
          <button className="btn danger" disabled={t.action.busy || (!em && !name)} onClick={save}><Icon name="flag" size={14} /> {em ? 'Save boundary' : 'Declare emergency'}</button>
        </>
      )}
    </>
  )
}

export function ToolPanel({ t, blockedCount }) {
  if (!t.tool) return null
  const Form = { road: RoadForm, shelter: ShelterForm, hazard: HazardForm, route: RouteForm, emergency: DeclareForm }[t.tool]
  return (
    <div className="float toolpanel">
      <div className="toolpanel-top">
        <span className="badge tone-blue">MAP CLICK MODE</span>
        <span className="muted small"><kbd>Esc</kbd> to exit</span>
        <button className="btn sm" onClick={() => t.setTool(null)}>Done</button>
      </div>
      <Form t={t} blockedCount={blockedCount} />
      <ErrorLine error={t.action.error} />
    </div>
  )
}
