// Operations: login, map tools, selected item actions, rescue queue, road risk, live feed,
// reconciliation, call-backs.
import { useState } from 'react'
import { DEFAULT_KEY, LEVEL_COLORS, PERSON_COLORS, SUPPLY_COLORS, SUPPLY_LEVELS, api, checkKey, fmtIST } from './api'
import { ErrorLine, Level, Panel, useAction } from './ui'

const CHENNAI_DEFAULT_NAME = 'Cyclone - Chennai'

// ---------- official login ----------

/** Passcode gate in the header. The demo passcode is pre-filled, so unlocking is one click. */
export function LoginBar({ officialKey, onKey }) {
  const [value, setValue] = useState(DEFAULT_KEY)
  const { busy, error, run } = useAction()
  const [bad, setBad] = useState(false)
  if (officialKey) {
    return (
      <div className="login on">
        <span>🔓 Official access</span>
        <button className="link" onClick={() => onKey('')}>lock</button>
      </div>
    )
  }
  const unlock = () => run(async () => {
    const ok = await checkKey(value)
    setBad(!ok)
    if (ok) onKey(value)
  })
  return (
    <form className="login" onSubmit={(e) => { e.preventDefault(); unlock() }}>
      <span>🔒 Locked</span>
      <input type="password" value={value} placeholder="official passcode" aria-label="Official passcode"
             onChange={(e) => setValue(e.target.value)} />
      <button className="primary" disabled={busy || !value}>Unlock</button>
      {bad && <span className="danger small">wrong passcode</span>}
      <ErrorLine error={error} />
    </form>
  )
}

// ---------- map tools ----------

const pointF = (p) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [p.lon, p.lat] }, properties: {} })

/**
 * State for the click-on-map tools. `tool` is one of:
 *   'road'      each click marks a blocked/flooded/risky circle on the road
 *   'shelter'   click places a new shelter, then fill in the form
 *   'emergency' two clicks = opposite corners of the emergency zone
 *   'hazard'    each click adds a corner of a hazard-zone polygon, then fill in the form
 */
export function useMapTools(refresh) {
  const [tool, setToolState] = useState(null)
  const [road, setRoad] = useState({ status: 'blocked', radius_m: 50, note: '' })
  const [shelterAt, setShelterAt] = useState(null)
  const [corners, setCorners] = useState([])
  const [vertices, setVertices] = useState([])
  const action = useAction(refresh)

  const setTool = (t) => {
    setToolState((cur) => (cur === t ? null : t))
    setShelterAt(null)
    setCorners([])
    setVertices([])
  }

  const onMapClick = (p) => {
    if (tool === 'road') {
      action.run(() => api('POST', '/api/roads', { lat: p.lat, lon: p.lon, ...road, source: 'official' }))
    } else if (tool === 'shelter') {
      setShelterAt(p)
    } else if (tool === 'emergency') {
      setCorners((c) => (c.length >= 2 ? [p] : [...c, p]))
    } else if (tool === 'hazard') {
      setVertices((v) => [...v, p])
    }
  }

  const draft = []
  if (shelterAt) draft.push(pointF(shelterAt))
  corners.forEach((c) => draft.push(pointF(c)))
  if (corners.length === 2) draft.push({ type: 'Feature', geometry: { type: 'Polygon', coordinates: [rectRing(corners)] }, properties: {} })
  vertices.forEach((v) => draft.push(pointF(v)))
  if (vertices.length === 2) {
    draft.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: vertices.map((v) => [v.lon, v.lat]) }, properties: {} })
  } else if (vertices.length >= 3) {
    const ring = [...vertices, vertices[0]].map((v) => [v.lon, v.lat])
    draft.push({ type: 'Feature', geometry: { type: 'Polygon', coordinates: [ring] }, properties: {} })
  }

  return { tool, setTool, onMapClick, draft, road, setRoad, shelterAt, setShelterAt, corners, setCorners,
    vertices, setVertices, action }
}

const HAZARD_KINDS = ['flood', 'surge', 'landslide', 'wind']
const levelOf = (s) => (s >= 0.6 ? 'SEVERE' : s >= 0.4 ? 'HIGH' : s >= 0.2 ? 'MODERATE' : 'LOW')

function HazardForm({ t }) {
  const [form, setForm] = useState({ name: '', kind: 'flood', severity: 0.8 })
  const n = t.vertices.length
  const save = () => t.action.run(async () => {
    await api('POST', '/api/hazards', {
      name: form.name, kind: form.kind, severity: Number(form.severity), source: 'official',
      area: t.vertices.map((v) => [v.lat, v.lon]),
    })
    t.setVertices([])
    setForm({ ...form, name: '' })
  })
  return (
    <div className="form">
      <p className="hint">
        {n < 3 ? `Click the map to add corner ${n + 1} of the zone (at least 3).` :
          `${n} corners. Keep clicking to refine, or save. Shelters inside HIGH/SEVERE zones are only used as a last resort.`}
      </p>
      {n > 0 && (
        <div className="row">
          <button onClick={() => t.setVertices(t.vertices.slice(0, -1))}>↶ Undo corner</button>
          <button onClick={() => t.setVertices([])}>Clear</button>
        </div>
      )}
      {n >= 3 && (
        <>
          <label>Name<input value={form.name} placeholder="e.g. Ashok Nagar canal overflow"
                            onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
          <label>Kind
            <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
              {HAZARD_KINDS.map((k) => <option key={k}>{k}</option>)}
            </select>
          </label>
          <label>Severity {Math.round(form.severity * 100)}% <Level level={levelOf(form.severity)} />
            <input type="range" min="0.1" max="1" step="0.05" value={form.severity}
                   onChange={(e) => setForm({ ...form, severity: Number(e.target.value) })} />
          </label>
          <button className="primary" disabled={t.action.busy || !form.name} onClick={save}>Save hazard zone</button>
        </>
      )}
    </div>
  )
}

function rectRing([a, b]) {
  const [s, n] = [Math.min(a.lat, b.lat), Math.max(a.lat, b.lat)]
  const [w, e] = [Math.min(a.lon, b.lon), Math.max(a.lon, b.lon)]
  return [[w, s], [e, s], [e, n], [w, n], [w, s]]
}

export function ToolsPanel({ t, emergency, refresh }) {
  const [shelter, setShelter] = useState({ name: '', capacity: 300, pincode: '' })
  const [emName, setEmName] = useState(CHENNAI_DEFAULT_NAME)
  const end = useAction(refresh)

  const saveShelter = () =>
    t.action.run(async () => {
      await api('POST', '/api/shelters', {
        name: shelter.name, lat: t.shelterAt.lat, lon: t.shelterAt.lon, capacity: Number(shelter.capacity),
        pincode: shelter.pincode || null, address: shelter.name,
      })
      t.setShelterAt(null)
      setShelter({ name: '', capacity: 300, pincode: '' })
    })

  const declare = () =>
    t.action.run(async () => {
      const ring = rectRing(t.corners).slice(0, 4).map(([lon, lat]) => [lat, lon])
      await api('POST', '/api/emergencies', { name: emName, kind: 'cyclone', zone: ring })
      t.setTool('emergency')
    })

  return (
    <Panel title="Map tools" right={t.tool ? <button className="link" onClick={() => t.setTool(t.tool)}>done</button> : null}>
      <div className="tools">
        <button className={t.tool === 'road' ? 'on' : ''} onClick={() => t.setTool('road')}>⛔ Mark road</button>
        <button className={t.tool === 'shelter' ? 'on' : ''} onClick={() => t.setTool('shelter')}>🏫 Add shelter</button>
        {emergency && (
          <button className={t.tool === 'hazard' ? 'on' : ''} onClick={() => t.setTool('hazard')}>✏️ Draw hazard</button>
        )}
        {!emergency && (
          <button className={t.tool === 'emergency' ? 'on' : ''} onClick={() => t.setTool('emergency')}>🚨 Declare</button>
        )}
      </div>

      {t.tool === 'hazard' && <HazardForm t={t} />}

      {t.tool === 'road' && (
        <div className="form">
          <p className="hint">Click on a road on the map. Each click marks a circle routes will avoid.</p>
          <div className="row">
            {['blocked', 'flooded', 'risky'].map((s) => (
              <button key={s} className={t.road.status === s ? 'on' : ''} onClick={() => t.setRoad({ ...t.road, status: s })}>{s}</button>
            ))}
          </div>
          <label>Radius
            <select value={t.road.radius_m} onChange={(e) => t.setRoad({ ...t.road, radius_m: Number(e.target.value) })}>
              {[30, 50, 100, 200, 400].map((r) => <option key={r} value={r}>{r} m</option>)}
            </select>
          </label>
          <label>Note
            <input value={t.road.note} placeholder="e.g. survivor report: waist-deep water"
                   onChange={(e) => t.setRoad({ ...t.road, note: e.target.value })} />
          </label>
        </div>
      )}

      {t.tool === 'shelter' && (
        <div className="form">
          {!t.shelterAt ? (
            <p className="hint">Click the shelter's location on the map.</p>
          ) : (
            <>
              <label>Name<input value={shelter.name} onChange={(e) => setShelter({ ...shelter, name: e.target.value })} /></label>
              <label>Capacity<input type="number" min="1" value={shelter.capacity}
                                    onChange={(e) => setShelter({ ...shelter, capacity: e.target.value })} /></label>
              <label>Pincode<input value={shelter.pincode} maxLength={6}
                                   onChange={(e) => setShelter({ ...shelter, pincode: e.target.value.replace(/\D/g, '') })} /></label>
              <button className="primary" disabled={t.action.busy || !shelter.name || !(shelter.capacity > 0)} onClick={saveShelter}>
                Save shelter
              </button>
            </>
          )}
        </div>
      )}

      {t.tool === 'emergency' && (
        <div className="form">
          <p className="hint">
            {t.corners.length < 2 ? `Click corner ${t.corners.length + 1} of 2 of the emergency zone.` :
              'Location tracking starts only inside this zone, only while the emergency is active.'}
          </p>
          {t.corners.length === 2 && (
            <>
              <label>Name<input value={emName} onChange={(e) => setEmName(e.target.value)} /></label>
              <button className="primary danger-btn" disabled={t.action.busy || !emName} onClick={declare}>Declare emergency</button>
            </>
          )}
        </div>
      )}

      {emergency && !t.tool && (
        <button className="link danger" disabled={end.busy}
                onClick={() => window.confirm(`End "${emergency.name}"? Location tracking stops.`) &&
                  end.run(() => api('POST', `/api/emergencies/${emergency.id}/end`))}>
          end emergency
        </button>
      )}
      <ErrorLine error={t.action.error || end.error} />
    </Panel>
  )
}

// ---------- selected map item ----------

export function SelectedPanel({ selected, data, refresh, onClose }) {
  const { busy, error, run } = useAction(refresh)
  const [cap, setCap] = useState('')
  if (!selected) return null
  const { layer, props } = selected
  let body = null

  if (layer === 'shelters') {
    const s = (data.shelters || []).find((x) => x.id === props.id) || props
    body = (
      <>
        <div className="big">{s.name}</div>
        <p className="small">
          <b className={s.status === 'closed' ? 'danger' : ''}>{s.status.toUpperCase()}</b> · capacity {s.capacity} ·
          assigned {s.assigned} · checked in {s.checked_in}
        </p>
        <div className="row">
          {s.status === 'open' ? (
            <button disabled={busy} onClick={() => window.confirm(`Close ${s.name}? Its people are moved to other shelters.`) &&
              run(() => api('PATCH', `/api/shelters/${s.id}`, { status: 'closed' }))}>Close shelter</button>
          ) : (
            <button disabled={busy} onClick={() => run(() => api('PATCH', `/api/shelters/${s.id}`, { status: 'open' }))}>Reopen</button>
          )}
        </div>
        <div className="row">
          <input type="number" min="1" placeholder={String(s.capacity)} value={cap} onChange={(e) => setCap(e.target.value)} />
          <button disabled={busy || !(cap > 0)} onClick={() => run(() => api('PATCH', `/api/shelters/${s.id}`, { capacity: Number(cap) })).then(() => setCap(''))}>
            Set capacity
          </button>
        </div>
        {s.hazard >= 0.4 && (
          <p className="small warn">⚠ Inside a {levelOf(s.hazard)} hazard zone: used only when no safe shelter has room.</p>
        )}
        {s.needs && <ShelterNeeds needs={s.needs} />}
        <SupplyEditor key={JSON.stringify(s.supplies || {})} shelter={s} busy={busy}
                      save={(supplies) => run(() => api('PATCH', `/api/shelters/${s.id}`, { supplies }))} />
      </>
    )
  } else if (layer === 'risk') {
    const c = (data.risk?.corridors || []).find((x) => x.id === props.id)
    if (!c) return null
    body = (
      <>
        <div className="big">{c.name}</div>
        <p className="small"><Level level={c.level} /> AI road flood risk {Math.round(c.score * 100)}% · {c.area}</p>
        <ul className="reasons">{c.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        <p className="muted small">
          Weather {Math.round(c.hazard * 100)}% × susceptibility {Math.round(c.susceptibility * 100)}% (low-lying, near water, past floods)
        </p>
        {c.block_id ? <p className="small">✓ Blocked for routing (road #{c.block_id})</p> : (
          <button className="primary" disabled={busy} onClick={() => run(() => api('POST', `/api/roads/risk/${c.id}/block`))}>
            ⛔ Block this road
          </button>
        )}
      </>
    )
  } else if (layer === 'roads') {
    body = (
      <>
        <div className="big">Road {props.status}</div>
        <p className="small">{props.note || 'no note'} · source: {props.source}</p>
        <div className="row">
          {['blocked', 'flooded', 'risky', 'cleared'].filter((x) => x !== props.status).map((st) => (
            <button key={st} disabled={busy} onClick={() => run(() => api('PATCH', `/api/roads/${props.id}?status=${st}`)).then(onClose)}>
              {st === 'cleared' ? '✓ Clear' : st}
            </button>
          ))}
        </div>
      </>
    )
  } else if (layer === 'hazards') {
    body = (
      <>
        <div className="big">{props.name}</div>
        <p className="small">{props.kind} zone · official severity {Math.round(props.severity * 100)}%</p>
        <button disabled={busy} onClick={() => window.confirm(`Delete hazard zone "${props.name}"?`) &&
          run(() => api('DELETE', `/api/hazards/${props.id}`)).then(onClose)}>Delete zone</button>
      </>
    )
  } else {
    return null
  }

  return (
    <Panel title="Selected" className="selected" right={<button className="link" onClick={onClose}>close</button>}>
      {body}
      <ErrorLine error={error} />
    </Panel>
  )
}

const NEED_LABELS = [['elderly', '👴 elderly'], ['disabled', '♿ disabled'], ['pregnant', '🤰 pregnant']]

/** Vulnerable people at this shelter: for supplies and care, never used to allocate places. */
function ShelterNeeds({ needs }) {
  return (
    <table className="areas needs">
      <thead><tr><th>Special needs</th><th>assigned</th><th>checked in</th></tr></thead>
      <tbody>
        {NEED_LABELS.map(([k, label]) => (
          <tr key={k}><td>{label}</td><td>{needs.assigned[k]}</td><td>{needs.checked_in[k]}</td></tr>
        ))}
      </tbody>
    </table>
  )
}

const SUPPLY_ITEMS = [['food', '🍚 Food'], ['water', '💧 Water'], ['medical', '🩺 Medical'], ['power', '🔌 Power']]

function SupplyEditor({ shelter, busy, save }) {
  const cur = shelter.supplies || {}
  const [form, setForm] = useState(() => Object.fromEntries(
    [...SUPPLY_ITEMS.map(([k]) => [k, cur[k] || 'unknown']), ['notes', cur.notes || '']]))
  const dirty = Object.keys(form).some((k) => form[k] !== (cur[k] || (k === 'notes' ? '' : 'unknown')))
  return (
    <div className="supplies">
      <div className="small muted">Supplies{cur.updated_at ? ` · updated ${fmtIST(cur.updated_at)}` : ''}</div>
      {SUPPLY_ITEMS.map(([k, label]) => (
        <div key={k} className="supply-row">
          <span>{label}</span>
          {SUPPLY_LEVELS.map((lvl) => (
            <button key={lvl} className={form[k] === lvl ? 'on' : ''}
                    style={form[k] === lvl ? { background: SUPPLY_COLORS[lvl], borderColor: SUPPLY_COLORS[lvl] } : undefined}
                    onClick={() => setForm((f) => ({ ...f, [k]: lvl }))}>{lvl === 'unknown' ? '?' : lvl}</button>
          ))}
        </div>
      ))}
      <input value={form.notes} maxLength={300} placeholder="notes, e.g. need 200 food packets, generator diesel low"
             onChange={(e) => { const notes = e.target.value; setForm((f) => ({ ...f, notes })) }} />
      <button className="primary" disabled={busy || !dirty} onClick={() => save(form)}>Save supplies</button>
    </div>
  )
}

// ---------- AI road flood risk ----------

export function RoadRiskPanel({ risk, refresh, onFocus }) {
  const { busy, error, run } = useAction(refresh)
  const [msg, setMsg] = useState(null)
  const list = risk?.corridors || []
  const pending = list.filter((c) => (c.level === 'HIGH' || c.level === 'SEVERE') && !c.block_id)
  const blockAll = () => window.confirm(`Mark ${pending.length} HIGH/SEVERE road(s) as flooded? Routes and shelter allocation will avoid them.`) &&
    run(async () => {
      const r = await api('POST', '/api/roads/risk/block-high')
      setMsg(`${r.blocked.length} road(s) blocked, ${r.already_blocked.length} already blocked`)
    })
  const mid = (c) => c.line.coordinates[Math.floor(c.line.coordinates.length / 2)]
  return (
    <Panel title="AI road flood risk">
      <p className="muted small">
        Key roads rated from rain, river flow, elevation, nearby water and past floods. Every score explains itself.
      </p>
      <div className="level-counts">
        {['SEVERE', 'HIGH', 'MODERATE', 'LOW'].map((l) => (
          <div key={l} style={{ borderColor: LEVEL_COLORS[l] }}><b>{list.filter((c) => c.level === l).length}</b><span>{l.toLowerCase()}</span></div>
        ))}
      </div>
      <button className="primary danger-btn wide" disabled={busy || pending.length === 0} onClick={blockAll}>
        ⛔ Block all high-risk roads ({pending.length})
      </button>
      {msg && <p className="muted small">{msg}</p>}
      <ErrorLine error={error} />
      {list.map((c) => (
        <div key={c.id} className="risk-row">
          <button className="zone" onClick={() => { const [lon, lat] = mid(c); onFocus({ kind: 'point', lat, lon }) }}>
            <span className="zone-name">{c.name}</span>
            <Level level={c.level} />
            <span className="muted small zone-why">{c.reasons.slice(0, 3).join(' · ') || 'no warning signs'}</span>
          </button>
          {c.block_id ? <span className="small ok">✓ blocked</span> : (
            <button className="small-btn" disabled={busy} onClick={() => run(() => api('POST', `/api/roads/risk/${c.id}/block`))}>Block</button>
          )}
        </div>
      ))}
    </Panel>
  )
}

// ---------- live SMS & sensor feed ----------

const SMS_ICON = { HELP: '🆘', SAFE: '✅', SHELTER: '🏫', STATUS: 'ℹ️', PING: '📍', UNKNOWN: '✉️' }

export function FeedPanel({ feed, locked }) {
  const list = feed || []
  return (
    <Panel title="Live SMS & sensor feed" right={locked ? '🔒' : `${list.length} latest`}>
      {locked ? <p className="muted small">Unlock with the official passcode to see incoming messages.</p> : (
        <>
          <p className="muted small">
            Feature phones text HELP / SAFE / SHELTER &lt;pincode&gt; / STATUS; the app sends “SS” location pings by SMS when
            there is no data. ESP32 + LoRa water sensors report road flooding.
          </p>
          {list.length === 0 && <p className="muted small">Nothing yet at this replay time.</p>}
          {list.map((i) => i.type === 'sms' ? (
            <div key={i.id} className={`feed-item sms ${i.kind}`}>
              <div className="feed-head">
                <span>{SMS_ICON[i.kind] || '✉️'} <b>{i.kind === 'PING' ? 'SS ping' : i.kind}</b> from {i.phone}</span>
                <span className="muted">{fmtIST(i.at).split(', ')[1]}</span>
              </div>
              <div className="feed-body">“{i.body}”</div>
              {i.reply && <div className="muted small">↩ {i.reply}</div>}
            </div>
          ) : (
            <div key={i.id} className={`feed-item sensor ${i.over ? 'over' : ''}`}>
              <div className="feed-head">
                <span>🌊 <b>Sensor {i.node_id}</b> {i.name}</span>
                <span className="muted">{fmtIST(i.at).split(', ')[1]}</span>
              </div>
              <div className="feed-body">
                Water <b>{Math.round(i.water_cm)} cm</b>{i.threshold_cm != null ? ` (threshold ${i.threshold_cm} cm)` : ''}
                {i.over && <b className="danger"> · ROAD FLOODED</b>}
                {i.battery_v != null && <span className="muted"> · {i.battery_v} V</span>}
                {i.rssi != null && <span className="muted"> · RSSI {i.rssi}</span>}
              </div>
            </div>
          ))}
        </>
      )}
    </Panel>
  )
}

// ---------- rescue queue ----------

const NEXT = { open: 'assigned', assigned: 'en_route', en_route: 'done' }
const STATUS_LABEL = { open: 'Open', assigned: 'Assigned', en_route: 'En route', done: 'Done', false_alarm: 'False alarm' }

function TaskCard({ t, refresh, onFocus }) {
  const [team, setTeam] = useState(t.team || '')
  const { busy, error, run } = useAction(refresh)
  const patch = (body) => run(() => api('PATCH', `/api/ops/rescue-tasks/${t.id}`, body))
  return (
    <div className={`task ${t.status}`}>
      <div className="task-head" onClick={() => onFocus({ kind: 'point', lat: t.lat, lon: t.lon })}>
        <b>#{t.id}</b>
        <span>{t.people.length} {t.people.length === 1 ? 'person' : 'people'}</span>
        <span className="prio">P{Math.round(t.priority)}</span>
        <span className={`tstatus ${t.status}`}>{STATUS_LABEL[t.status]}{t.team ? ` · ${t.team}` : ''}</span>
      </div>
      {t.outage_area && <div className="small warn">⚠ likely network outage area: silence may be the network</div>}
      <ul className="reasons">{t.reasons.slice(0, 3).map((r) => <li key={r}>{r}</li>)}</ul>
      <div className="row">
        {t.status === 'open' && (
          <>
            <input value={team} placeholder="team, e.g. NDRF Boat 3" onChange={(e) => setTeam(e.target.value)} />
            <button className="primary" disabled={busy || !team} onClick={() => patch({ status: 'assigned', team })}>Assign</button>
          </>
        )}
        {(t.status === 'assigned' || t.status === 'en_route') && (
          <button className="primary" disabled={busy} onClick={() => patch({ status: NEXT[t.status] })}>
            → {STATUS_LABEL[NEXT[t.status]]}
          </button>
        )}
        <button disabled={busy} onClick={() => patch({ status: 'false_alarm' })}>False alarm</button>
      </div>
      <ErrorLine error={error} />
    </div>
  )
}

export function RescuePanel({ tasks, emergency, refresh, onFocus }) {
  const ops = useAction(refresh)
  const [msg, setMsg] = useState(null)
  if (!emergency) return null
  const list = tasks || []
  const run = (path, label) => ops.run(async () => {
    const r = await api('POST', path)
    setMsg(label(r))
  })
  return (
    <Panel title={`Rescue queue (${list.length})`}>
      <div className="row">
        <button disabled={ops.busy} onClick={() => run('/api/ops/detect', (r) => `Detector: ${r.tasks} task(s)`)}>Run detector now</button>
        <button disabled={ops.busy} onClick={() => run('/api/ops/allocate', (r) => `Allocated ${r.people} people, ${r.unassigned} unassigned, ${r.moved.length} moved`)}>
          Allocate shelters now
        </button>
      </div>
      {msg && <p className="muted small">{msg}</p>}
      <ErrorLine error={ops.error} />
      {list.length === 0 && <p className="muted small">No one needs rescue right now. The detector re-checks every minute.</p>}
      {list.map((t) => <TaskCard key={t.id} t={t} refresh={refresh} onFocus={onFocus} />)}
    </Panel>
  )
}

// ---------- reconciliation & call-backs ----------

const BUCKETS = [
  ['in_shelter', 'in shelter', PERSON_COLORS.SAFE],
  ['safe_elsewhere', 'safe elsewhere', '#66bb6a'],
  ['needs_rescue', 'needs rescue', PERSON_COLORS.RESCUE],
  ['watch', 'watch', PERSON_COLORS.WATCH],
  ['unaccounted', 'unaccounted', PERSON_COLORS.UNKNOWN],
]

export function ReconPanel({ recon }) {
  if (!recon) return null
  const total = recon.total || 0
  return (
    <Panel title={`Accounted for? (${total.toLocaleString('en-IN')} people)`}>
      <div className="stack">
        {BUCKETS.map(([k, , c]) => (
          <div key={k} style={{ flex: recon.counts[k] || 0, background: c }} title={`${k}: ${recon.counts[k] || 0}`} />
        ))}
      </div>
      <div className="legend">
        {BUCKETS.map(([k, label, c]) => (
          <span key={k}><i style={{ background: c }} />{label} <b>{recon.counts[k] || 0}</b></span>
        ))}
      </div>
      {recon.split_groups.length > 0 && (
        <p className="small warn">⚠ {recon.split_groups.length} famil{recon.split_groups.length === 1 ? 'y' : 'ies'} split: some members safe, others not</p>
      )}
      {recon.by_area.length > 0 && (
        <table className="areas">
          <thead><tr><th>Area (pincode)</th><th>total</th><th>rescue</th><th>unacc.</th></tr></thead>
          <tbody>
            {recon.by_area.slice(0, 6).map((a) => (
              <tr key={a.area}><td>{a.area}</td><td>{a.total}</td><td className={a.needs_rescue ? 'danger' : ''}>{a.needs_rescue}</td><td>{a.unaccounted}</td></tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  )
}

export function CallbacksPanel({ callbacks }) {
  if (!callbacks || callbacks.length === 0) return null
  return (
    <Panel title={`SOS call-backs (${callbacks.length})`} className="callbacks">
      <p className="muted small">Help requests by SMS with no location. Call them back.</p>
      {callbacks.map((c) => (
        <div key={c.id} className="callback">
          <b>{c.name}</b> · <a href={`tel:${c.phone}`}>{c.phone}</a> · {c.pincode || 'no pincode'}
          <div className="small">{c.note} · {fmtIST(c.sos_at)}</div>
        </div>
      ))}
    </Panel>
  )
}
