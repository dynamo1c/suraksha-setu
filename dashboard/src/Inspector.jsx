// Zone 5: the selected-item card pinned at the top of the right dock.
import { useState } from 'react'
import { TaskLifecycle, Thread, Timeline } from './Rescue'
import { SuggestBox, WaitChip } from './Dispatch'
import { StaffingBox } from './ShelterOps'
import { REPORT_LABEL, SUPPLY_LEVELS, api, fmtIST, shelterFill, shelterTone } from './api'
import { FacilityBody, KIND_LABEL } from './Facilities'
import { GaugeBody } from './LivePanels'
import { Badge, Bar, ConfirmButton, ErrorLine, Icon, Level, useAction } from './ui'

const levelOf = (s) => (s >= 0.6 ? 'SEVERE' : s >= 0.4 ? 'HIGH' : s >= 0.2 ? 'MODERATE' : 'LOW')
const SUPPLY_ITEMS = [['food', 'Food'], ['water', 'Water'], ['medical', 'Medical'], ['power', 'Power']]

export function NeedsBadges({ needs, which = 'assigned' }) {
  const n = needs?.[which] || {}
  return (
    <div className="needs">
      <Badge tone={n.elderly ? 'amber' : 'neutral'}>Elderly <b className="num">{n.elderly || 0}</b></Badge>
      <Badge tone={n.disabled ? 'amber' : 'neutral'}>Disabled <b className="num">{n.disabled || 0}</b></Badge>
      <Badge tone={n.pregnant ? 'amber' : 'neutral'}>Pregnant <b className="num">{n.pregnant || 0}</b></Badge>
    </div>
  )
}

export function scoreClass(t) {
  return t.reasons?.some((r) => r.startsWith('SOS')) ? 'sos' : t.max_score >= 60 ? 'rescue' : 'watch'
}

function SupplyEditor({ shelter, busy, save }) {
  const cur = shelter.supplies || {}
  const [form, setForm] = useState(() => Object.fromEntries(
    [...SUPPLY_ITEMS.map(([k]) => [k, cur[k] || 'unknown']), ['notes', cur.notes || '']]))
  const dirty = Object.keys(form).some((k) => form[k] !== (cur[k] || (k === 'notes' ? '' : 'unknown')))
  return (
    <div className="supply-grid">
      <div className="insp-kind">SUPPLIES{cur.updated_at ? ` · UPDATED ${fmtIST(cur.updated_at).toUpperCase()}` : ''}</div>
      {SUPPLY_ITEMS.map(([k, label]) => (
        <div key={k} className="supply-row">
          <span>{label}</span>
          <div className="seg">
            {SUPPLY_LEVELS.map((lvl) => (
              <button key={lvl} className={form[k] === lvl ? `on ${lvl}` : ''} onClick={() => setForm((f) => ({ ...f, [k]: lvl }))}>
                {lvl === 'unknown' ? '?' : lvl}
              </button>
            ))}
          </div>
        </div>
      ))}
      <input className="input" value={form.notes} maxLength={300} placeholder="Notes, e.g. need 200 food packets, insulin"
             onChange={(e) => { const notes = e.target.value; setForm((f) => ({ ...f, notes })) }} />
      <button className="btn primary" disabled={busy || !dirty} onClick={() => save(form)}>Save supplies</button>
    </div>
  )
}

function ShelterBody({ s, busy, run }) {
  const [cap, setCap] = useState('')
  const patch = (body) => run(() => api('PATCH', `/api/shelters/${s.id}`, body))
  return (
    <>
      <div className="insp-main">
      <div className="row">
        <Badge tone={s.status === 'open' ? 'green' : s.status === 'standby' ? 'neutral' : 'red'}>{s.status.toUpperCase()}</Badge>
        <span className="small">{{ official: 'Official shelter', building: 'Opened building', camp: 'Relief camp' }[s.kind] || 'Shelter'}</span>
        <span className="muted small">Pincode <span className="mono">{s.pincode || '-'}</span>{s.contact_phone ? <> · <a href={`tel:${s.contact_phone}`}>{s.contact_phone}</a></> : null}</span>
      </div>
      <div className="kv">
        <div><span>Allocated</span><b>{s.assigned}</b></div>
        <div><span>Checked in</span><b>{s.checked_in}</b></div>
        <div><span>Capacity</span><b>{s.capacity}</b></div>
      </div>
      <Bar value={shelterFill(s)} tone={shelterTone(s)} marker={s.capacity ? s.checked_in / s.capacity : 0} />
      {s.hazard >= 0.4 && <div className="warn-line"><Icon name="alert" size={14} /> Inside a {levelOf(s.hazard)} hazard zone: used only when no safe shelter has room.</div>}
      <div><div className="insp-kind" style={{ marginBottom: 4 }}>SPECIAL NEEDS (ALLOCATED) · FOR SUPPLIES, NOT ALLOCATION</div><NeedsBadges needs={s.needs} /></div>
      <SupplyEditor key={JSON.stringify(s.supplies || {})} shelter={s} busy={busy} save={(supplies) => patch({ supplies })} />
      <div className="row">
        <input className="input" type="number" min="1" placeholder={`capacity ${s.capacity}`} value={cap} onChange={(e) => setCap(e.target.value)} />
        <button className="btn sm" disabled={busy || !(cap > 0)} onClick={() => patch({ capacity: Number(cap) }).then(() => setCap(''))}>Set capacity</button>
        {s.status === 'open' ? (
          <ConfirmButton className="btn sm danger-soft" disabled={busy} confirmLabel="Confirm close"
                         title={`Close ${s.name}: everyone sent here gets another shelter automatically`}
                         onConfirm={() => patch({ status: s.kind === 'official' ? 'standby' : 'closed' })}>
            Close shelter
          </ConfirmButton>
        ) : <button className="btn sm green-soft" disabled={busy} title="People nearby are sent here automatically"
                    onClick={() => patch({ status: 'open' })}>{s.status === 'standby' ? 'Open shelter' : 'Reopen shelter'}</button>}
      </div>
      </div>
      {s.status === 'open' && <div className="insp-side"><StaffingBox shelterId={s.id} /></div>}
    </>
  )
}

function TaskBody({ t, data, refresh }) {
  const [tab, setTab] = useState('thread')
  return (
    <>
      <div className="insp-main">
      <div className="row">
        <span className={`score ${scoreClass(t)}`}>{Math.round(t.priority)}<small>{scoreClass(t).toUpperCase()}</small></span>
        {t.outage_area && <Badge tone="amber">Outage cluster</Badge>}
        {t.kind === 'zone' && <Badge tone="red">Zone sweep</Badge>}
        <WaitChip t={t} />
      </div>
      <div className="tags">{t.reasons.map((r) => <span key={r} className={`tag ${r.startsWith('SOS') ? 'red' : ''}`}>{r}</span>)}</div>
      <div className="stack" style={{ gap: 3 }}>
        {t.people.map((p) => (
          <div key={p.id} className="row small" style={{ justifyContent: 'space-between' }}>
            <span>{p.name || `#${p.id}`}</span>
            {p.phone && <a className="mono" href={`tel:${p.phone}`}><Icon name="phone" size={12} /> {p.phone}</a>}
          </div>
        ))}
      </div>
      {['open', 'assigned', 'en_route'].includes(t.status) && <SuggestBox t={t} refresh={refresh} />}
      <TaskLifecycle t={t} teams={data.teams} shelters={data.shelters} refresh={refresh} />
      </div>
      <div className="insp-side">
      <div className="seg">
        {[['thread', `Messages${t.messages ? ` (${t.messages})` : ''}`], ['timeline', 'Timeline']].map(([k, l]) => (
          <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>
      {tab === 'thread' ? <Thread taskId={t.id} tick={`${t.messages}-${t.status}`} /> : <Timeline taskId={t.id} tick={`${t.status}-${t.reply?.at}`} />}
      </div>
    </>
  )
}

function RoadBody({ r, busy, run, changes }) {
  const hit = (changes || []).filter((c) => c.road_block_id === r.id)
  return (
    <>
      {r.cause && <p className="small" style={{ margin: 0 }}><b>{r.cause.replace('_', ' ')}</b>{r.line ? ' · exact road stretch (crossing roads stay open)' : ' · area block'}</p>}
      <p className="small" style={{ margin: 0 }}>{hit.length ? <b>{hit.length} household{hit.length === 1 ? '' : 's'} ({hit.reduce((a, c) => a + c.people, 0)} people) rerouted because of this road</b> : 'No household route used this road.'}</p>
      <div className="row"><Badge tone={r.status === 'flooded' ? 'blue' : r.status === 'risky' ? 'amber' : 'red'}>{r.status.toUpperCase()}</Badge>
        <span className="muted small">source: {r.source} · {fmtIST(r.updated_at)}</span></div>
      <p className="small" style={{ margin: 0 }}>{r.note || 'No note'}</p>
      <div className="row">
        {['blocked', 'flooded', 'risky'].filter((x) => x !== r.status).map((st) => (
          <button key={st} className="btn sm" disabled={busy} onClick={() => run(() => api('PATCH', `/api/roads/${r.id}?status=${st}`))}>Mark {st}</button>
        ))}
        <button className="btn sm green-soft" disabled={busy} onClick={() => run(() => api('PATCH', `/api/roads/${r.id}?status=cleared`))}><Icon name="check" size={13} /> Clear road</button>
      </div>
    </>
  )
}

function RiskBody({ c, busy, run }) {
  return (
    <>
      <div className="row"><Level level={c.level} score={c.score} /><span className="muted small">{c.area} · {c.elevation_m} m above sea level</span></div>
      <div className="tags">{c.reasons.map((r) => <span key={r} className="tag">{r}</span>)}</div>
      <p className="muted small" style={{ margin: 0 }}>
        Weather & rivers {Math.round(c.hazard * 100)}% × susceptibility {Math.round(c.susceptibility * 100)}% (low-lying, near water, past floods)
      </p>
      {c.block_id ? <Badge tone="blue"><Icon name="check" size={12} /> Blocked for routing (road #{c.block_id})</Badge> : (
        <button className="btn danger" disabled={busy} onClick={() => run(() => api('POST', `/api/roads/risk/${c.id}/block`))}>
          <Icon name="block" size={14} /> Block this road
        </button>
      )}
    </>
  )
}

function HazardBody({ h, live, busy, run, onReshape }) {
  const [sev, setSev] = useState(h.severity)
  return (
    <>
      <div className="row"><Level level={levelOf(h.severity)} score={h.severity} /><span className="muted small">{h.kind} · set by {h.source}</span></div>
      <p className="small" style={{ margin: 0 }}><b className="num">{h.people_inside || 0}</b> {h.people_inside === 1 ? 'person' : 'people'} inside, not yet in a shelter or marked safe
        {h.severity >= 0.4 && h.people_inside ? ' · a zone sweep is in the Rescue tab' : ''}</p>
      {h.blocks_routes ? <div className="warn-line"><Icon name="block" size={14} /> Impassable: routing avoids this whole zone.</div>
        : <p className="muted small" style={{ margin: 0 }}>Does not block routes (only marks shelters unsafe and raises rescue priority).</p>}
      {live && <p className="small" style={{ margin: 0 }}>Live suggestion: <b>{Math.round(live.score * 100)}%</b> {live.level} · {live.reasons[0] || 'no warning signs'}</p>}
      <label className="field">
        <span className="row">Adjust severity <b className="num">{Math.round(sev * 100)}%</b> <Level level={levelOf(sev)} /></span>
        <input type="range" min="0.05" max="1" step="0.05" value={sev} onChange={(e) => setSev(Number(e.target.value))} />
      </label>
      <div className="row">
        <button className="btn primary sm" disabled={busy || sev === h.severity} onClick={() => run(() => api('PATCH', `/api/hazards/${h.id}`, { severity: sev }))}>Save severity</button>
        {live && <button className="btn sm" disabled={busy} onClick={() => setSev(Math.round(live.score * 100) / 100)}>Use live {Math.round(live.score * 100)}%</button>}
        <button className="btn sm" onClick={() => onReshape?.(h)}><Icon name="pencil" size={13} /> Reshape / block routes</button>
        <ConfirmButton className="btn sm danger-soft" disabled={busy} confirmLabel="Confirm delete"
                       onConfirm={() => run(() => api('DELETE', `/api/hazards/${h.id}`))}>Delete zone</ConfirmButton>
      </div>
    </>
  )
}

function SensorBody({ n, busy, run }) {
  const demo = n.id === 'DEMO-SN1'
  return (
    <>
      <div className="row"><Badge tone={n.road_status === 'flooded' ? 'blue' : 'green'}>{n.road_status === 'flooded' ? 'ROAD FLOODED' : 'OK'}</Badge>
        <span className="muted small">last reading {fmtIST(n.at)}</span></div>
      <Bar value={(n.water_cm || 0) / (n.threshold_cm * 1.5)} tone={n.water_cm >= n.threshold_cm ? 'red' : 'blue'} marker={1 / 1.5} />
      <p className="small" style={{ margin: 0 }}>Water <b className="num">{n.water_cm ?? '-'} cm</b> · threshold {n.threshold_cm} cm · battery {n.battery_v ?? '-'} V · RSSI {n.rssi ?? '-'}</p>
      {demo && (
        <div className="row">
          <button className="btn sm danger-soft" disabled={busy} onClick={() => run(() => api('POST', '/api/ops/demo/sensor', { water_cm: 45 }))}>Simulate spike</button>
          <button className="btn sm" disabled={busy} onClick={() => run(() => api('POST', '/api/ops/demo/sensor', { water_cm: 5 }))}>Reset</button>
        </div>
      )}
    </>
  )
}

export function ReportBody({ r, busy, run }) {
  const act = (what) => run(() => api('POST', `/api/ops/reports/${r.id}/${what}`))
  return (
    <>
      <div className="row">
        <Badge tone={r.status === 'new' ? 'amber' : r.status === 'verified' ? 'violet' : 'neutral'}>{r.status.toUpperCase()}</Badge>
        {r.source === 'sms' && <Badge tone="blue">BY SMS</Badge>}
        <span className="muted small">{fmtIST(r.at)}</span>
      </div>
      {r.note && <p className="small" style={{ margin: 0 }}>“{r.note}”</p>}
      <p className="small muted" style={{ margin: 0 }}>{r.people ? `${r.people} people · ` : ''}from {r.name || `citizen #${r.citizen_id}`} {r.phone ? `· ${r.phone}` : ''} · at the reporter's last location</p>
      {r.status !== 'blocked' && r.status !== 'dismissed' && (
        <div className="row">
          <button className="btn sm danger-soft" disabled={busy} onClick={() => act('block')}
            title="A circle around the spot becomes a road block: routing avoids it and affected households are rerouted">Make road block</button>
          {r.status === 'new' && <button className="btn sm" disabled={busy} onClick={() => act('verify')} title="Show it on citizens' maps">Verify</button>}
          <button className="btn sm" disabled={busy} onClick={() => act('dismiss')}>Dismiss</button>
        </div>
      )}
    </>
  )
}

const KIND = { reports: 'CITIZEN REPORT', facilities: 'FACILITY', gauges: 'RIVER GAUGE · FLOOD HUB STYLE', shelters: 'SHELTER', tasks: 'RESCUE TASK', roads: 'ROAD BLOCK', risk: 'AI ROAD RISK', hazards: 'HAZARD ZONE', sensors: 'FLOOD SENSOR' }

export default function Inspector({ selected, data, refresh, onClose, onFly, onReshape, fallback = null, backLabel }) {
  const { busy, error, run } = useAction(refresh)
  if (!selected) return fallback
  const { layer, id } = selected
  const find = (list) => (list || []).find((x) => String(x.id) === String(id))
  let title, body, at
  if (layer === 'facilities') {
    const f = find(data.facilities) || selected.obj
    if (!f) return fallback
    title = f.name || KIND_LABEL[f.kind]
    at = { kind: 'point', lat: f.lat, lon: f.lon, zoom: 16 }
    body = <FacilityBody key={`${f.id}:${f.designated}:${f.shelter_id}`} f={f} busy={busy} run={run} />
  } else if (layer === 'gauges') {
    const g = find(data.live?.gauges)
    if (!g) return fallback
    title = `${g.river} · ${g.name}, ${g.state}`
    at = { kind: 'point', lat: g.lat, lon: g.lon, zoom: 10 }
    body = <GaugeBody g={g} />
  } else if (layer === 'shelters') {
    const s = find(data.shelters)
    if (!s) return fallback
    title = s.name
    at = { kind: 'point', lat: s.lat, lon: s.lon, zoom: 15 }
    body = <ShelterBody s={s} busy={busy} run={run} />
  } else if (layer === 'tasks') {
    const t = find(data.tasks)
    if (!t) return fallback
    title = `Task #${t.id} · ${t.people.length} ${t.people.length === 1 ? 'person' : 'people'} (${t.households} household${t.households === 1 ? '' : 's'})`
    at = { kind: 'point', lat: t.lat, lon: t.lon, zoom: 15 }
    body = <TaskBody t={t} data={data} refresh={refresh} />
  } else if (layer === 'roads') {
    const r = find(data.roads)
    if (!r) return fallback
    title = r.road_name || `Road #${r.id}`
    const ring = r.area.coordinates[0]
    at = { kind: 'point', lon: ring[0][0], lat: ring[0][1], zoom: 15 }
    body = <RoadBody r={r} busy={busy} run={run} changes={data.changes} />
  } else if (layer === 'risk') {
    const c = find(data.risk?.corridors)
    if (!c) return fallback
    title = c.name
    const xs = c.line.coordinates
    at = { kind: 'bounds', bounds: [[Math.min(...xs.map((p) => p[0])), Math.min(...xs.map((p) => p[1]))], [Math.max(...xs.map((p) => p[0])), Math.max(...xs.map((p) => p[1]))]] }
    body = <RiskBody c={c} busy={busy} run={run} />
  } else if (layer === 'hazards') {
    const h = find(data.hazards)
    if (!h) return fallback
    title = h.name || `Hazard ${h.id}`
    const xs = h.area.coordinates[0]
    at = { kind: 'bounds', bounds: [[Math.min(...xs.map((p) => p[0])), Math.min(...xs.map((p) => p[1]))], [Math.max(...xs.map((p) => p[0])), Math.max(...xs.map((p) => p[1]))]] }
    const live = (data.severity?.zones || []).find((z) => z.hazard_zone_id === h.id)
    body = <HazardBody key={h.severity} h={h} live={live} busy={busy} run={run} onReshape={onReshape} />
  } else if (layer === 'reports') {
    const r = find(data.reports)
    if (!r) return fallback
    title = REPORT_LABEL[r.kind] || r.kind
    at = { kind: 'point', lat: r.lat, lon: r.lon, zoom: 16 }
    body = <ReportBody r={r} busy={busy} run={run} />
  } else if (layer === 'sensors') {
    const n = find(data.sensors)
    if (!n) return fallback
    title = `${n.id} · ${n.name}`
    at = { kind: 'point', lat: n.lat, lon: n.lon, zoom: 15 }
    body = <SensorBody n={n} busy={busy} run={run} />
  } else {
    return fallback
  }
  return (
    <div className="inspector full">
      {backLabel && <button className="insp-back" onClick={onClose}><Icon name="close" size={12} /> Back to {backLabel}</button>}
      <div className="insp-head">
        <div className="grow">
          <div className="insp-kind">{KIND[layer]}</div>
          <div className="insp-title">{title}</div>
        </div>
        <button className="icon-btn" title="Fly to" onClick={() => onFly(at)}><Icon name="locate" size={15} /></button>
        <button className="icon-btn" title="Close" onClick={onClose}><Icon name="close" size={15} /></button>
      </div>
      <div className="insp-body">
        {body}
        <ErrorLine error={error} />
      </div>
    </div>
  )
}
