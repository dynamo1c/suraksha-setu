// Zone 2 (top): the floating tool rail and the form for the active tool.
import GroupAssign from './GroupAssign'
import { useEffect, useState } from 'react'
import { C, api } from './api'
import { areaKm2, bufferLine, ringOf } from './geo'
import { ConfirmButton, ErrorLine, Icon, Level, useAction } from './ui'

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
 *   'emergency' declaring is a task in three steps: 1 draw the area, 2 choose its shelters
 *               (nothing is saved yet), 3 review and declare: shelters open and allocation runs
 *               BEFORE phones hear about it, so their first update carries the shelter.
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
  const [done, setDone] = useState(null)                // last one-click result in "Add shelter" mode: {text, undo}
  const [declStep, setDeclStep] = useState('area')      // declaring: area | shelters | review
  // The shelter step's choices, kept here until "Declare": preview from the API, official ids
  // switched OFF (all start ON), directory buildings picked, relief camps placed.
  const [plan, setPlan] = useState(null)
  const [declName, setDeclName] = useState(null)        // name suggested by the warning card
  const [declKind, setDeclKind] = useState(null)        // ... and its kind (cyclone / flood / landslide)
  const action = useAction(refresh)

  const setTool = (t) => {
    setToolState((cur) => (cur === t ? null : t))
    setPoints([])
    setPicked(null)
    setRoadMsg(null)
    setEditZone(null)
    setEditBoundary(null)
    setDeclStep('area')
    setPlan(null)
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
      // One click: a building or a standby official shelter opens at once (with Undo); an empty spot
      // gets the relief-camp form, already filled in.
      const hospital = p.facility && (p.facility.kind === 'hospital' || p.facility.kind === 'clinic')
      if (p.facility && !hospital) {
        const f = p.facility
        setPoints([])
        setFacility(null)
        action.run(async () => {
          const r = await api('POST', '/api/facilities/activate', { ids: [f.id], skip_hazard: false })
          const ids = r.shelter_ids || []
          setDone({ text: `Opened ${f.name || 'the building'} as a shelter`,
            undo: ids.length ? () => Promise.all(ids.map((id) => api('DELETE', `/api/shelters/${id}`))) : null })
        })
      } else if (p.shelter) {
        const sh = p.shelter
        setPoints([])
        action.run(async () => {
          await api('PATCH', `/api/shelters/${sh.id}`, { status: 'open' })
          setDone({ text: `Opened ${sh.name} (official shelter)`, undo: () => api('PATCH', `/api/shelters/${sh.id}`, { status: 'standby' }) })
        })
      } else {
        setDone(null)
      }
    } else if (tool === 'emergency' && declStep !== 'area') {
      planClick(p)
    } else if (tool === 'emergency' || tool === 'hazard') {
      if (drawMode !== 'freehand') setPoints((v) => [...v, p])
    } else if (tool === 'sosarea') {
      setPoints((c) => (c.length >= 2 ? [p] : [...c, p]))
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

  // Shelter step: a click on a plan point switches it; an empty spot becomes a relief camp.
  const planClick = (p) => {
    if (!plan?.preview) return
    const [type, id] = (p.plan || '').split(':')
    const flip = (set, x) => { const n = new Set(set); if (n.has(x)) n.delete(x); else n.add(x); return n }
    if (type === 'o') setPlan((v) => ({ ...v, off: flip(v.off, Number(id)) }))
    else if (type === 'f') setPlan((v) => ({ ...v, picked: flip(v.picked, Number(id)) }))
    else if (type === 'c') setPlan((v) => ({ ...v, camps: v.camps.filter((_, i) => i !== Number(id)) }))
    else if (p.lat !== undefined) setPlan((v) => ({ ...v, camps: [...v.camps, { name: `Relief camp ${v.camps.length + 1}`, lat: p.lat, lon: p.lon, capacity: 200 }] }))
  }

  const drawing = tool === 'hazard' || tool === 'emergency'
  const shaping = tool === 'hazard' || (tool === 'emergency' && declStep === 'area')
  // The polygon being drawn: the corners themselves, or a buffer around a corridor's centre line.
  const ring = !drawing ? [] : drawMode === 'corridor' ? (points.length >= 2 ? bufferLine(points, width / 2) : []) : points
  const draft = shaping ? points.map((p, i) => pointF(p, { i, kind: 'v' })) : []
  if (drawing && !shaping && ring.length >= 3) {
    draft.push({ type: 'Feature', geometry: { type: 'Polygon', coordinates: [[...ring, ring[0]].map((v) => [v.lon, v.lat])] }, properties: {} })
  }
  // SOS area: click the centre, then the edge
  const sosCircle = tool === 'sosarea' && points.length === 2
    ? [points[0].lat, points[0].lon, Math.max(100, Math.round(lenM([[points[0].lon, points[0].lat], [points[1].lon, points[1].lat]])))] : null
  if (tool === 'sosarea' && points.length) {
    draft.push(pointF(points[0], { kind: 'v', i: 0 }))
    if (sosCircle) draft.push({ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [circleRing(...sosCircle)] } })
  }
  if (tool === 'emergency' && declStep !== 'area' && plan?.preview) {
    for (const o of plan.preview.official) draft.push(pointF(o, { kind: 'plan', pid: `o:${o.id}`, type: 'official', on: !plan.off.has(o.id), name: o.name, cap: o.capacity }))
    for (const f of plan.preview.candidates) {
      const on = plan.picked.has(f.id)
      draft.push(pointF(f, { kind: 'plan', pid: `f:${f.id}`, type: f.suggested ? 'suggested' : 'candidate', on, name: f.name || f.kind, cap: f.capacity }))
    }
    plan.camps.forEach((c, i) => draft.push(pointF(c, { kind: 'plan', pid: `c:${i}`, type: 'camp', on: true, name: c.name, cap: c.capacity })))
  }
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

  const goStep = async (step) => {
    setDeclStep(step)
    if (step === 'shelters' && !plan?.preview) {
      setPlan({ loading: true, off: new Set(), picked: new Set(), camps: [] })
      try {
        const preview = await api('POST', '/api/ops/shelter-plan/preview', { zone: ring.map((v) => [v.lat, v.lon]) })
        setPlan((v) => ({ ...v, loading: false, preview }))
      } catch (e) {
        setPlan((v) => ({ ...v, loading: false, error: e.message }))
      }
    }
  }
  // Going back to redraw the area forgets the shelter step's preview (a new area has other shelters).
  useEffect(() => { if (declStep === 'area') setPlan(null) }, [declStep])
  const planning = tool === 'emergency' && declStep !== 'area'

  // The warning card's recommended boundary, loaded as editable corners of a new emergency.
  const declareWith = (ring, name, kind) => {
    setTool(null)
    const pts = ring.map(([lat, lon]) => ({ lat, lon }))
    if (pts.length > 1 && pts[0].lat === pts.at(-1).lat && pts[0].lon === pts.at(-1).lon) pts.pop()
    setDrawMode('corners')
    setDeclName(name || null)
    setDeclKind(kind || null)
    setToolState('emergency')
    setPoints(pts)
  }

  return { tool, setTool, declareWith, declName, declKind, sosCircle, refresh, onMapClick, draft, road, setRoad, points, setPoints, routes, setRoutes, routeLines, action,
    declStep, goStep, plan, setPlan, planning,
    drawMode, setDrawMode: (d) => { setDrawMode(d); if (d === 'freehand' || drawMode === 'corridor' || d === 'corridor') setPoints([]) },
    width, setWidth, ring, editor, editZone, editBoundary, startEdit, startBoundaryEdit, facility, setFacility, done, setDone,
    roadMode, setRoadMode: (mode) => { setRoadMode(mode); setPicked(null); setPoints([]); setRoadMsg(null) },
    picked, setPicked, roadMsg, setRoadMsg }
}

const TOOLS = [
  [null, 'inspect', 'Inspect'],
  ['road', 'block', 'Mark road'],
  ['shelter', 'shelter', 'Add shelter'],
  ['hazard', 'hazard', 'Draw hazard'],
  ['route', 'route', 'Test safe route'],
  ['sosarea', 'target', 'Select SOS area'],
]

export function ToolRail({ t, emergency }) {
  return (
    <div className="float toolrail" role="toolbar" aria-label="Map tools">
      {TOOLS.map(([key, icon, label]) => {
        const disabled = (key === 'hazard' || key === 'sosarea') && !emergency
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
const circleRing = (lat, lon, r) => Array.from({ length: 65 }, (_, i) => {
  const a = (i / 64) * 2 * Math.PI
  return [lon + (r * Math.sin(a)) / (111320 * Math.cos((lat * Math.PI) / 180)), lat + (r * Math.cos(a)) / 111320]
})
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
  const at = t.points[0]
  const b = t.facility
  const hospital = b && (b.kind === 'hospital' || b.kind === 'clinic')
  const stamp = new Date().toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
  const [f, setF] = useState({ name: '', capacity: 200, pincode: '' })
  const undo = () => t.action.run(async () => { await t.done.undo(); t.setDone(null) })
  const save = () => t.action.run(async () => {
    const name = f.name.trim() || `Relief camp (${stamp})`
    const r = await api('POST', '/api/shelters', { name, lat: at.lat, lon: at.lon, capacity: Number(f.capacity) || 200,
      pincode: f.pincode || null, address: name, kind: 'camp' })
    t.setDone({ text: `Relief camp "${name}" added`, undo: () => api('DELETE', `/api/shelters/${r.id}`) })
    t.setPoints([])
    setF({ name: '', capacity: 200, pincode: '' })
  })
  return (
    <>
      <h4>Add shelters</h4>
      {t.done && (
        <div className="route-line">
          <Icon name="check" size={14} /><span style={{ flex: 1 }}>{t.done.text}. Allocation re-runs now.</span>
          {t.done.undo && <button className="btn sm" disabled={t.action.busy} onClick={undo}>Undo</button>}
        </div>
      )}
      {hospital ? (
        <p className="small">{b.name || 'This hospital'} is a hospital: kept for patients, never a shelter. Pick a grey building, a green-ringed official shelter, or click an empty spot for a relief camp.</p>
      ) : !at ? (
        <p className="muted small">
          One click does it: a <b>grey building</b> (school, college, hall) opens as a shelter, a <b>green-ringed official shelter</b> opens
          for this emergency, and an <b>empty spot</b> becomes a relief camp. Hospitals are hidden in this mode.
        </p>
      ) : (
        <>
          <p className="small" style={{ margin: 0 }}><b>New relief camp</b> (temporary) here. The name and size can be changed later.</p>
          <label className="field">Name<input className="input" value={f.name} placeholder={`Relief camp (${stamp})`} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
          <div className="row">
            <label className="field">People<input className="input" type="number" min="10" value={f.capacity} onChange={(e) => setF({ ...f, capacity: e.target.value })} /></label>
            <label className="field">Pincode<input className="input" value={f.pincode} maxLength={6} onChange={(e) => setF({ ...f, pincode: e.target.value })} /></label>
          </div>
          <button className="btn primary" disabled={t.action.busy} onClick={save}>Add relief camp</button>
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

function SosAreaForm({ t }) {
  return (
    <>
      <h4>Select SOS area</h4>
      <p>{t.points.length === 0 ? 'Click the centre of the locality.' : t.points.length === 1 ? 'Now click the edge of the circle.'
        : `Radius ${km(t.sosCircle[2])}: every task still waiting for a team inside it. Click again to start a new circle.`}</p>
      {t.sosCircle && <GroupAssign circle={t.sosCircle} refresh={t.refresh} compact />}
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

const STEPS = [['area', 'Area'], ['shelters', 'Shelters'], ['review', 'Declare']]

function Steps({ t }) {
  const at = STEPS.findIndex(([k]) => k === t.declStep)
  return (
    <div className="steps">
      {STEPS.map(([k, label], i) => <span key={k} className={i === at ? 'on' : i < at ? 'done' : ''}>{i + 1} · {label}</span>)}
    </div>
  )
}

/** What the shelter step has chosen so far. */
function chosen(plan) {
  if (!plan?.preview) return { official: [], buildings: [], camps: [], places: 0 }
  const official = plan.preview.official.filter((o) => !plan.off.has(o.id))
  const buildings = plan.preview.candidates.filter((f) => plan.picked.has(f.id))
  const camps = plan.camps
  const places = [...official, ...buildings, ...camps].reduce((a, x) => a + (Number(x.capacity) || 0), 0)
  return { official, buildings, camps, places }
}

function DeclareForm({ t }) {
  const em = t.editBoundary
  const [name, setName] = useState(t.declName || 'Cyclone - Chennai')
  const [kind, setKind] = useState(t.declKind || 'cyclone')
  const ok = t.ring.length >= 3
  if (em) {
    const save = () => t.action.run(async () => {
      await api('PATCH', `/api/emergencies/${em.id}`, { zone: t.ring.map((v) => [v.lat, v.lon]) })
      t.setTool(null)
    })
    return (
      <>
        <h4>Redraw emergency boundary</h4>
        <ShapeTools t={t} what="boundary" />
        {ok && <button className="btn danger" disabled={t.action.busy} onClick={save}><Icon name="flag" size={14} /> Save boundary</button>}
      </>
    )
  }
  return (
    <>
      <h4>Declare emergency</h4>
      <Steps t={t} />
      {t.declStep === 'area' && (
        <>
          <ShapeTools t={t} what="boundary" />
          {ok && (
            <>
              <label className="field">Name<input className="input" value={name} onChange={(e) => setName(e.target.value)} /></label>
              <div className="seg">{['cyclone', 'flood', 'landslide'].map((k) => <button key={k} className={kind === k ? 'on' : ''} onClick={() => setKind(k)}>{k}</button>)}</div>
              <p>Location tracking runs only inside this boundary, only while the emergency is active.</p>
            </>
          )}
          <button className="btn primary" disabled={!ok || !name.trim()} onClick={() => t.goStep('shelters')}>Next: choose shelters</button>
        </>
      )}
      {t.declStep === 'shelters' && <PlanStep t={t} />}
      {t.declStep === 'review' && <ReviewStep t={t} name={name} kind={kind} />}
    </>
  )
}

function PlanStep({ t }) {
  const plan = t.plan
  const [more, setMore] = useState(false)
  if (!plan || plan.loading) return <p className="muted">Finding shelters inside the boundary…</p>
  if (plan.error) return <p className="error-line">{plan.error}</p>
  const pv = plan.preview
  const c = chosen(plan)
  const reg = pv.registered
  const setAll = (on) => t.setPlan((v) => ({ ...v, off: on ? new Set() : new Set(pv.official.map((o) => o.id)) }))
  const flip = (pid) => t.onMapClick({ plan: pid })
  const suggested = pv.candidates.filter((f) => f.suggested)
  const shown = [...pv.candidates.filter((f) => plan.picked.has(f.id)), ...suggested.filter((f) => !plan.picked.has(f.id)).slice(0, more ? 40 : 8)]
  const setCamp = (i, patch) => t.setPlan((v) => ({ ...v, camps: v.camps.map((x, k) => (k === i ? { ...x, ...patch } : x)) }))
  const cover = reg.people ? Math.min(c.places / reg.people, 1) : (c.places ? 1 : 0)
  return (
    <>
      <p>On the map: click a <b>green</b> official shelter to switch it, a <b>grey</b> building to add it, an <b>empty spot</b> for a relief camp. Nothing is saved until you declare.</p>
      <div className="plan-sum">
        <div><b className="num">{c.official.length + c.buildings.length + c.camps.length}</b><span>shelters</span></div>
        <div><b className="num">{c.places.toLocaleString('en-IN')}</b><span>places</span></div>
        <div><b className="num">{reg.people}</b><span>registered here</span></div>
      </div>
      <div className="bar"><div className={`bar-fill tone-${cover >= 1 ? 'green' : 'amber'}`} style={{ width: `${cover * 100}%` }} /></div>
      <div className="plan-head"><b>Official shelters</b><span className="muted small">{c.official.length}/{pv.official.length} on</span>
        {pv.official.length > 0 && <><button className="link" onClick={() => setAll(true)}>all on</button><button className="link" onClick={() => setAll(false)}>all off</button></>}</div>
      {pv.official.length === 0 && <p className="small">No fixed official shelters in this area. Add buildings or relief camps.</p>}
      <div className="plan-list">
        {pv.official.map((o) => (
          <label key={o.id} className="plan-row">
            <span className="switch"><input type="checkbox" checked={!plan.off.has(o.id)} onChange={() => flip(`o:${o.id}`)} /><span /></span>
            <span className="grow ellip" title={o.name}>{o.name}</span><span className="muted small num">{o.capacity}</span>
          </label>
        ))}
      </div>
      <div className="plan-head"><b>Buildings</b><span className="muted small">{c.buildings.length} added · {pv.candidates.length} in the area</span></div>
      <div className="plan-list">
        {shown.map((f) => (
          <div key={f.id} className="plan-row">
            <button className={`btn sm ${plan.picked.has(f.id) ? 'green-soft' : ''}`} onClick={() => flip(`f:${f.id}`)} title={plan.picked.has(f.id) ? 'Remove' : 'Add as a shelter'}>
              <Icon name={plan.picked.has(f.id) ? 'check' : 'plus'} size={12} /></button>
            <span className="grow ellip" title={f.name}>{f.name || f.kind}</span><span className="muted small num">{f.capacity}</span>
          </div>
        ))}
        {suggested.length > 8 && <button className="link" onClick={() => setMore(!more)}>{more ? 'fewer suggestions' : 'more suggestions'}</button>}
      </div>
      <div className="plan-head"><b>Relief camps</b><span className="muted small">click an empty spot on the map</span></div>
      {plan.camps.map((cp, i) => (
        <div key={i} className="plan-row">
          <input className="input grow" value={cp.name} onChange={(e) => setCamp(i, { name: e.target.value })} />
          <input className="input num" style={{ width: 64 }} type="number" min="10" value={cp.capacity} onChange={(e) => setCamp(i, { capacity: e.target.value })} />
          <button className="btn sm" title="Remove" onClick={() => flip(`c:${i}`)}><Icon name="close" size={12} /></button>
        </div>
      ))}
      <div className="row">
        <button className="btn sm" onClick={() => t.goStep('area')}>Back</button>
        <button className="btn primary grow" onClick={() => t.goStep('review')}>Next: review</button>
      </div>
    </>
  )
}

function ReviewStep({ t, name, kind }) {
  const c = chosen(t.plan)
  const reg = t.plan?.preview?.registered || { people: 0, households: 0 }
  const n = c.official.length + c.buildings.length + c.camps.length
  const declare = () => t.action.run(async () => {
    const zone = t.ring.map((v) => [v.lat, v.lon])
    await api('POST', '/api/emergencies', { name: name.trim(), kind, zone, shelters: {
      official: c.official.map((o) => o.id), facilities: c.buildings.map((f) => f.id),
      camps: c.camps.map((x) => ({ name: x.name.trim() || 'Relief camp', lat: x.lat, lon: x.lon, capacity: Number(x.capacity) || 200 })) } })
    t.setTool(null)
  })
  return (
    <>
      <dl className="review">
        <div><dt>Emergency</dt><dd><b>{name}</b> · {kind}</dd></div>
        <div><dt>Area</dt><dd className="num">{areaKm2(t.ring).toFixed(1)} km²</dd></div>
        <div><dt>Opens at once</dt><dd>{c.official.length} official · {c.buildings.length} buildings · {c.camps.length} camps = <b className="num">{c.places.toLocaleString('en-IN')}</b> places</dd></div>
        <div><dt>Placed at once</dt><dd>{reg.households} household{reg.households === 1 ? '' : 's'} with a home pin here; everyone else seconds after their phone's first location</dd></div>
      </dl>
      {n === 0 && <div className="warn-line"><span>No shelters chosen: phones get the alert without a shelter until you add some.</span></div>}
      {n > 0 && reg.people > c.places && <div className="warn-line"><span>{reg.people} people registered here but only {c.places} places.</span></div>}
      <div className="row">
        <button className="btn sm" onClick={() => t.goStep('shelters')}>Back</button>
        <ConfirmButton className="btn danger grow" disabled={t.action.busy} confirmLabel="Tap again: declare and alert phones" onConfirm={declare}>
          <Icon name="flag" size={14} /> {t.action.busy ? 'Declaring…' : 'Declare emergency'}
        </ConfirmButton>
      </div>
    </>
  )
}

export function ToolPanel({ t, blockedCount }) {
  if (!t.tool) return null
  const Form = { road: RoadForm, shelter: ShelterForm, hazard: HazardForm, route: RouteForm, emergency: DeclareForm, sosarea: SosAreaForm }[t.tool]
  return (
    <div className={`float toolpanel${t.tool === 'emergency' ? ' wide' : ''}`}>
      <div className="toolpanel-top">
        <span className="badge tone-blue">MAP CLICK MODE</span>
        <span className="muted small"><kbd>Esc</kbd> to exit</span>
        <button className="btn sm" onClick={() => t.setTool(null)}>{t.tool === 'emergency' ? 'Cancel' : 'Done'}</button>
      </div>
      <Form t={t} blockedCount={blockedCount} />
      <ErrorLine error={t.action.error} />
    </div>
  )
}
