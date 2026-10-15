// Zone 2 (top): the floating tool rail and the form for the active tool.
import { useEffect, useState } from 'react'
import { C, api } from './api'
import { ErrorLine, Icon, Level, useAction } from './ui'

const pointF = (p, props = {}) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [p.lon, p.lat] }, properties: props })
const levelOf = (s) => (s >= 0.6 ? 'SEVERE' : s >= 0.4 ? 'HIGH' : s >= 0.2 ? 'MODERATE' : 'LOW')
const km = (m) => (m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m)} m`)
const mins = (s) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : `${Math.max(Math.round(s / 60), 1)} min`)

function rectRing([a, b]) {
  const [s, n] = [Math.min(a.lat, b.lat), Math.max(a.lat, b.lat)]
  const [w, e] = [Math.min(a.lon, b.lon), Math.max(a.lon, b.lon)]
  return [[w, s], [e, s], [e, n], [w, n], [w, s]]
}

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
  const [road, setRoad] = useState({ status: 'blocked', radius_m: 50, note: '' })
  const [points, setPoints] = useState([])           // shelter spot, hazard corners, emergency corners, route A/B
  const [routes, setRoutes] = useState(null)         // { foot, car } results of the route test
  const action = useAction(refresh)

  const setTool = (t) => {
    setToolState((cur) => (cur === t ? null : t))
    setPoints([])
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
      action.run(() => api('POST', '/api/roads', { lat: p.lat, lon: p.lon, ...road, source: 'official' }))
    } else if (tool === 'shelter') {
      setPoints([p])
    } else if (tool === 'emergency') {
      setPoints((c) => (c.length >= 2 ? [p] : [...c, p]))
    } else if (tool === 'hazard') {
      setPoints((v) => [...v, p])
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

  const draft = points.map((p, i) => pointF(p, { i }))
  if (tool === 'emergency' && points.length === 2) {
    draft.push({ type: 'Feature', geometry: { type: 'Polygon', coordinates: [rectRing(points)] }, properties: {} })
  }
  if (tool === 'hazard' && points.length === 2) {
    draft.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: points.map((v) => [v.lon, v.lat]) }, properties: {} })
  } else if (tool === 'hazard' && points.length >= 3) {
    const ring = [...points, points[0]].map((v) => [v.lon, v.lat])
    draft.push({ type: 'Feature', geometry: { type: 'Polygon', coordinates: [ring] }, properties: {} })
  }
  const routeLines = ['car', 'foot'].flatMap((profile) => {
    const r = routes?.[profile]
    return r?.ok ? [{ type: 'Feature', properties: { profile }, geometry: { type: 'LineString', coordinates: r.points.map(([lat, lon]) => [lon, lat]) } }] : []
  })

  return { tool, setTool, onMapClick, draft, road, setRoad, points, setPoints, routes, setRoutes, routeLines, action }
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

function RoadForm({ t }) {
  return (
    <>
      <h4>Mark road</h4>
      <p>Each click marks a circle that every route and shelter allocation avoids at once.</p>
      <div className="seg">
        {['blocked', 'flooded', 'risky'].map((s) => (
          <button key={s} className={t.road.status === s ? 'on' : ''} onClick={() => t.setRoad({ ...t.road, status: s })}>{s}</button>
        ))}
      </div>
      <label className="field">Radius
        <select className="input" value={t.road.radius_m} onChange={(e) => t.setRoad({ ...t.road, radius_m: Number(e.target.value) })}>
          {[30, 50, 100, 200, 400].map((r) => <option key={r} value={r}>{r} m</option>)}
        </select>
      </label>
      <label className="field">Note
        <input className="input" value={t.road.note} placeholder="e.g. survivor report: waist-deep water"
               onChange={(e) => t.setRoad({ ...t.road, note: e.target.value })} />
      </label>
    </>
  )
}

function ShelterForm({ t }) {
  const [f, setF] = useState({ name: '', capacity: 300, pincode: '' })
  const at = t.points[0]
  const save = () => t.action.run(async () => {
    await api('POST', '/api/shelters', { name: f.name, lat: at.lat, lon: at.lon, capacity: Number(f.capacity), pincode: f.pincode || null, address: f.name })
    t.setPoints([])
    setF({ name: '', capacity: 300, pincode: '' })
  })
  return (
    <>
      <h4>Add shelter</h4>
      {!at ? <p>Click the shelter's location on the map.</p> : (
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

function HazardForm({ t }) {
  const [f, setF] = useState({ name: '', kind: 'flood', severity: 0.8 })
  const n = t.points.length
  const save = () => t.action.run(async () => {
    await api('POST', '/api/hazards', { name: f.name, kind: f.kind, severity: Number(f.severity), source: 'official', area: t.points.map((v) => [v.lat, v.lon]) })
    t.setPoints([])
    setF({ ...f, name: '' })
  })
  return (
    <>
      <h4>Draw hazard zone <span className="muted small">{n} corner{n === 1 ? '' : 's'}</span></h4>
      <p>{n < 3 ? `Click corner ${n + 1} (at least 3).` : 'Keep clicking to refine, or save. Shelters inside HIGH/SEVERE zones become last resort.'}</p>
      {n > 0 && (
        <div className="row">
          <button className="btn sm" onClick={() => t.setPoints(t.points.slice(0, -1))}>Undo corner</button>
          <button className="btn sm" onClick={() => t.setPoints([])}>Clear</button>
        </div>
      )}
      {n >= 3 && (
        <>
          <label className="field">Name<input className="input" value={f.name} placeholder="e.g. Ashok Nagar canal overflow" onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
          <div className="seg">
            {['flood', 'surge', 'landslide', 'wind'].map((k) => <button key={k} className={f.kind === k ? 'on' : ''} onClick={() => setF({ ...f, kind: k })}>{k}</button>)}
          </div>
          <label className="field">
            <span className="row">Severity <b className="num">{Math.round(f.severity * 100)}%</b> <Level level={levelOf(f.severity)} /></span>
            <input type="range" min="0.1" max="1" step="0.05" value={f.severity} onChange={(e) => setF({ ...f, severity: Number(e.target.value) })} />
          </label>
          <button className="btn primary" disabled={t.action.busy || !f.name} onClick={save}>Save hazard zone</button>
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
  const [name, setName] = useState('Cyclone - Chennai')
  const declare = () => t.action.run(async () => {
    const ring = rectRing(t.points).slice(0, 4).map(([lon, lat]) => [lat, lon])
    await api('POST', '/api/emergencies', { name, kind: 'cyclone', zone: ring })
    t.setTool(null)
  })
  return (
    <>
      <h4>Declare emergency</h4>
      <p>{t.points.length < 2 ? `Click corner ${t.points.length + 1} of 2.` : 'Location tracking starts only inside this zone, only while the emergency is active.'}</p>
      {t.points.length === 2 && (
        <>
          <label className="field">Name<input className="input" value={name} onChange={(e) => setName(e.target.value)} /></label>
          <button className="btn danger" disabled={t.action.busy || !name} onClick={declare}><Icon name="flag" size={14} /> Declare emergency</button>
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
