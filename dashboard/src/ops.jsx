// Right-dock operations tabs: Rescue, Shelters, Road risk, SMS & sensors.
import { useState } from 'react'
import { LEVEL_COLORS, api, lowSupplies, shelterFill, shelterTone, timeIST } from './api'
import { NeedsBadges, scoreClass } from './Inspector'
import { Badge, Bar, Empty, ErrorLine, Icon, Level, Section, useAction } from './ui'

function LockNote({ what }) {
  return <div className="lock-note"><Icon name="lock" size={16} /> Unlock official access to see {what}.</div>
}

const bboxOf = (coords) => [[Math.min(...coords.map((p) => p[0])), Math.min(...coords.map((p) => p[1]))],
  [Math.max(...coords.map((p) => p[0])), Math.max(...coords.map((p) => p[1]))]]

// ---------- rescue ----------

const STATUS_LABEL = { open: 'Open', assigned: 'Dispatched', en_route: 'En route' }
const FILTERS = [
  ['all', 'All'],
  ['sos', 'SOS priority'],
  ['outage', 'Outage clusters'],
  ['dispatched', 'Dispatched'],
  ['callbacks', 'SMS call-backs'],
]

function TaskCard({ t, refresh, onPick, onFly, selected }) {
  const [assigning, setAssigning] = useState(false)
  const [team, setTeam] = useState('')
  const { busy, error, run } = useAction(refresh)
  const patch = (body) => run(() => api('PATCH', `/api/ops/rescue-tasks/${t.id}`, body))
  const cls = scoreClass(t)
  return (
    <div className={`card ${selected ? 'selected' : ''}`}>
      <div className="card-head">
        <span className={`score ${cls}`}>{Math.round(t.priority)}<small>{cls.toUpperCase()}</small></span>
        <div className="grow" onClick={onPick} style={{ cursor: 'pointer' }}>
          <div className="card-title">Task #{t.id}</div>
          <div className="card-sub num">{t.people.length} {t.people.length === 1 ? 'person' : 'people'} · {t.households} household{t.households === 1 ? '' : 's'}</div>
        </div>
        <span className={`status-dot ${t.status}`}>{STATUS_LABEL[t.status]}{t.team ? ` · ${t.team}` : ''}</span>
      </div>
      <div className="tags">
        {t.outage_area && <span className="tag amber">Outage cluster</span>}
        {t.reasons.slice(0, 4).map((r) => <span key={r} className={`tag ${r.startsWith('SOS') ? 'red' : ''}`}>{r}</span>)}
      </div>
      {assigning ? (
        <form className="row" onSubmit={(e) => { e.preventDefault(); patch({ status: 'assigned', team }).then(() => setAssigning(false)) }}>
          <input className="input" autoFocus value={team} placeholder="Team, e.g. NDRF Boat 3" onChange={(e) => setTeam(e.target.value)} />
          <button className="btn primary sm" disabled={busy || !team}>Dispatch</button>
          <button type="button" className="btn sm" onClick={() => setAssigning(false)}>Cancel</button>
        </form>
      ) : (
        <div className="card-actions">
          <button className="btn sm" onClick={onFly}><Icon name="locate" size={13} /> Locate</button>
          {t.status === 'open' && <button className="btn sm primary" onClick={() => setAssigning(true)}><Icon name="users" size={13} /> Assign team</button>}
          {t.status === 'assigned' && <button className="btn sm" disabled={busy} onClick={() => patch({ status: 'en_route' })}>Mark en route</button>}
          <button className="btn sm green-soft" disabled={busy} onClick={() => patch({ status: 'done' })}><Icon name="check" size={13} /> Mark rescued</button>
        </div>
      )}
      <ErrorLine error={error} />
    </div>
  )
}

function CallbackCard({ c, refresh }) {
  const { busy, error, run } = useAction(refresh)
  return (
    <div className="card red">
      <div className="card-head">
        <Icon name="phone" size={16} />
        <div className="grow">
          <div className="card-title">{c.name} · <a className="mono" href={`tel:${c.phone}`}>{c.phone}</a></div>
          <div className="card-sub">{c.note} · pincode {c.pincode || '-'} · {timeIST(c.sos_at)}</div>
        </div>
        <button className="btn sm" disabled={busy} onClick={() => run(() => api('POST', `/api/ops/sos-callbacks/${c.id}/handled`))}>
          <Icon name="check" size={13} /> Handled
        </button>
      </div>
      <ErrorLine error={error} />
    </div>
  )
}

export function RescueTab({ tasks, callbacks, emergency, locked, scenario, refresh, onSelect, onFly, selected }) {
  const [filter, setFilter] = useState('all')
  const ops = useAction(refresh)
  const [msg, setMsg] = useState(null)
  if (locked) return <LockNote what="the rescue queue and SOS call-backs" />
  if (!emergency) return <Empty>No active emergency. Declare one from the top bar to start rescue operations.</Empty>
  const list = tasks || []
  const cbs = callbacks || []
  const count = {
    all: list.length,
    sos: list.filter((t) => scoreClass(t) === 'sos').length,
    outage: list.filter((t) => t.outage_area).length,
    dispatched: list.filter((t) => t.status !== 'open').length,
    callbacks: cbs.length,
  }
  const shown = list.filter((t) => filter === 'all' || (filter === 'sos' && scoreClass(t) === 'sos') ||
    (filter === 'outage' && t.outage_area) || (filter === 'dispatched' && t.status !== 'open'))
  const runOp = (path, label) => ops.run(async () => setMsg(label(await api('POST', path))))
  return (
    <>
      <div className="chips">
        {FILTERS.map(([k, label]) => (
          <button key={k} className={`chip ${filter === k ? 'on' : ''} ${k === 'callbacks' && cbs.length ? 'red' : ''}`} onClick={() => setFilter(k)}>
            {label} <span className="num">{count[k]}</span>
          </button>
        ))}
      </div>
      <div className="row">
        <button className="btn sm" disabled={ops.busy} onClick={() => runOp('/api/ops/detect', (r) => `Detector: ${r.tasks} task(s)`)}>
          <Icon name="activity" size={13} /> Run detector
        </button>
        <button className="btn sm" disabled={ops.busy} onClick={() => runOp('/api/ops/allocate', (r) => `Allocated ${r.people} people · ${r.unassigned} without shelter · ${r.moved.length} moved`)}>
          <Icon name="refresh" size={13} /> Allocate shelters
        </button>
        {msg && <span className="muted small">{msg}</span>}
      </div>
      <ErrorLine error={ops.error} />
      {(filter === 'all' || filter === 'callbacks') && cbs.length > 0 && (
        <Section title={`SMS call-backs · no GPS (${cbs.length})`}>
          {cbs.map((c) => <CallbackCard key={c.id} c={c} refresh={refresh} />)}
        </Section>
      )}
      {filter !== 'callbacks' && (
        <Section title={`Rescue tasks (${shown.length})`} right={<span className="muted small">detector re-runs every minute</span>}>
          {shown.length === 0 && (
            <Empty>{list.length === 0 && scenario && !scenario.tactical
              ? 'No simulated citizens in this replay. The full stranded-person rescue simulation runs in Cyclone Michaung (Dec 2023).'
              : 'No tasks in this view.'}</Empty>
          )}
          {shown.map((t) => (
            <TaskCard key={t.id} t={t} refresh={refresh} selected={selected?.layer === 'tasks' && String(selected.id) === String(t.id)}
                      onPick={() => onSelect({ layer: 'tasks', id: t.id })}
                      onFly={() => { onSelect({ layer: 'tasks', id: t.id }); onFly({ kind: 'point', lat: t.lat, lon: t.lon, zoom: 15 }) }} />
          ))}
        </Section>
      )}
      {filter === 'callbacks' && cbs.length === 0 && <Empty>No feature-phone HELP messages waiting for a call-back.</Empty>}
    </>
  )
}

// ---------- shelters ----------

const SHELTER_FILTERS = [
  ['all', 'All', () => true],
  ['open', 'Open', (s) => s.status === 'open'],
  ['filling', 'Filling >80%', (s) => s.status === 'open' && shelterFill(s) > 0.8],
  ['low', 'Low supplies', (s) => lowSupplies(s).length > 0],
  ['closed', 'Closed', (s) => s.status === 'closed'],
]

export function SheltersTab({ shelters, scenario, onDeploy, refresh, onSelect, onFly, selected }) {
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState('all')
  const ops = useAction(refresh)
  const [msg, setMsg] = useState(null)
  const list = shelters || []
  const open = list.filter((s) => s.status === 'open')
  const needle = q.trim().toLowerCase()
  const test = SHELTER_FILTERS.find(([k]) => k === filter)[2]
  const shown = list.filter((s) => test(s) && (!needle || s.name.toLowerCase().includes(needle) || (s.pincode || '').includes(needle)))
  const sum = (k) => list.reduce((a, s) => a + s[k], 0)
  return (
    <>
      <div className="summary">
        <div style={{ borderTopColor: 'var(--green)' }}><b>{open.length}/{list.length}</b><span>open</span></div>
        <div><b>{open.reduce((a, s) => a + s.capacity, 0).toLocaleString('en-IN')}</b><span>places</span></div>
        <div style={{ borderTopColor: 'var(--blue)' }}><b>{sum('assigned').toLocaleString('en-IN')}</b><span>allocated</span></div>
        <div style={{ borderTopColor: 'var(--green)' }}><b>{sum('checked_in').toLocaleString('en-IN')}</b><span>checked in</span></div>
      </div>
      <div className="row">
        <div className="input row" style={{ gap: 6, padding: '0 8px' }}>
          <Icon name="search" size={14} />
          <input style={{ border: 'none', outline: 'none', flex: 1, minWidth: 0 }} value={q} placeholder="Search name or pincode" onChange={(e) => setQ(e.target.value)} />
        </div>
        <button className="btn sm primary" disabled={ops.busy} title="Re-run allocation for everyone not yet in a shelter"
                onClick={() => ops.run(async () => { const r = await api('POST', '/api/ops/allocate'); setMsg(`${r.people} people allocated · ${r.unassigned} without shelter · ${r.moved.length} moved`) })}>
          <Icon name="refresh" size={13} /> Rebalance all
        </button>
      </div>
      {msg && <p className="muted small" style={{ margin: 0 }}>{msg}</p>}
      <ErrorLine error={ops.error} />
      <div className="chips">
        {SHELTER_FILTERS.map(([k, label, f]) => (
          <button key={k} className={`chip ${filter === k ? 'on' : ''}`} onClick={() => setFilter(k)}>{label} <span className="num">{list.filter(f).length}</span></button>
        ))}
      </div>
      {shown.length === 0 && (list.length === 0 && scenario?.deployable ? (
        <div className="lock-note"><Icon name="shelter" size={16} />
          <span>No shelters in this region yet. <button className="link" onClick={onDeploy}>Deploy the DEMO shelter plan</button> or place one with Add shelter.</span>
        </div>
      ) : <Empty>No shelters match.</Empty>)}
      {shown.map((s) => {
        const low = lowSupplies(s)
        const isSel = selected?.layer === 'shelters' && String(selected.id) === String(s.id)
        return (
          <div key={s.id} className={`card ${isSel ? 'selected' : ''}`}>
            <div className="card-head">
              <div className="grow">
                <div className="card-title">{s.name.replace(/^DEMO /, '')}</div>
                <div className="card-sub">Pincode <span className="mono">{s.pincode || '-'}</span>{s.hazard >= 0.4 && <span style={{ color: 'var(--amber)' }}> · in hazard zone</span>}</div>
              </div>
              {s.status === 'closed' ? <Badge tone="red">CLOSED</Badge> : <span className="num small"><b>{s.assigned}</b>/{s.capacity}</span>}
            </div>
            <Bar value={shelterFill(s)} tone={shelterTone(s)} marker={s.capacity ? s.checked_in / s.capacity : 0} />
            <div className="row" style={{ justifyContent: 'space-between' }}>
              <NeedsBadges needs={s.needs} />
              {low.map((k) => <Badge key={k} tone={s.supplies[k] === 'out' ? 'red' : 'amber'}>{k} {s.supplies[k]}</Badge>)}
            </div>
            <div className="card-actions">
              <button className="btn sm" onClick={() => onFly({ kind: 'point', lat: s.lat, lon: s.lon, zoom: 15 })}><Icon name="locate" size={13} /> Locate</button>
              <button className="btn sm" onClick={() => onSelect({ layer: 'shelters', id: s.id })}><Icon name="pencil" size={13} /> Edit / inspect</button>
              <span className="muted small" style={{ marginLeft: 'auto' }}>{s.checked_in} checked in</span>
            </div>
          </div>
        )
      })}
    </>
  )
}

// ---------- road risk ----------

const KIND_LABEL = { reroute: 'REROUTED', reassigned: 'NEW SHELTER', no_route: 'NO SAFE ROUTE' }
const KIND_TONE = { reroute: 'blue', reassigned: 'amber', no_route: 'red' }

/** Households whose route or shelter changed because of a blocked road / closed shelter. */
export function Reroutes({ changes, onRoute, onFly, highlight, filterBlock }) {
  const list = (changes || []).filter((c) => !filterBlock || c.road_block_id === filterBlock)
  if (!list.length) return filterBlock ? <p className="muted small" style={{ margin: 0 }}>No household was using this road.</p> : null
  const people = list.reduce((a, c) => a + c.people, 0)
  return (
    <Section title={`Rerouted households · ${list.length} (${people} people)`} right={<span className="muted small">pushed to phones · SMS for no-data</span>}>
      {list.map((c) => {
        const on = highlight && c.route && highlight === c.route
        return (
          <div key={c.id} className={`card ${on ? 'selected' : ''}`}>
            <div className="card-head">
              <Badge tone={KIND_TONE[c.kind]}>{KIND_LABEL[c.kind]}</Badge>
              <div className="grow">
                <div className="card-title">{c.names.join(', ') || c.unit_key} <span className="muted small">· {c.people} {c.people === 1 ? 'person' : 'people'}</span></div>
                <div className="card-sub num">{c.old_shelter && c.old_shelter !== c.new_shelter ? `${c.old_shelter.replace('DEMO ', '')} → ` : ''}
                  {(c.new_shelter || 'no shelter').replace('DEMO ', '')} · {c.old_m ? `${(c.old_m / 1000).toFixed(1)} → ` : ''}{c.new_m ? `${(c.new_m / 1000).toFixed(1)} km` : '—'} · {timeIST(c.at)}</div>
              </div>
            </div>
            <div className="feed-reply">“{c.message}”</div>
            {c.phones.length > 0 && <div className="card-sub">SMS queued to {c.phones.join(', ')}</div>}
            {c.route && (
              <div className="card-actions">
                <button className="btn sm" onClick={() => {
                  onRoute(on ? null : c.route)
                  if (!on) onFly({ kind: 'bounds', bounds: bboxOf(c.route.coordinates) })
                }}><Icon name="route" size={13} /> {on ? 'Hide route' : 'Show new route'}</button>
              </div>
            )}
          </div>
        )
      })}
    </Section>
  )
}

export function RoadsTab({ risk, roads, scenario, changes, onRoute, highlight, refresh, onSelect, onFly, selected }) {
  const { busy, error, run } = useAction(refresh)
  const [msg, setMsg] = useState(null)
  const list = risk?.corridors || []
  const pending = list.filter((c) => (c.level === 'HIGH' || c.level === 'SEVERE') && !c.block_id)
  const blockAll = () => window.confirm(`Mark ${pending.length} HIGH/SEVERE road(s) as flooded? Routes and shelter allocation will avoid them.`) &&
    run(async () => {
      const r = await api('POST', '/api/roads/risk/block-high')
      setMsg(`${r.blocked.length} road(s) blocked, ${r.already_blocked.length} already blocked`)
    })
  const active = roads || []
  return (
    <>
      <Reroutes changes={changes} onRoute={onRoute} onFly={onFly} highlight={highlight} />
      <div className="summary">
        {['SEVERE', 'HIGH', 'MODERATE', 'LOW'].map((l) => (
          <div key={l} style={{ borderTopColor: LEVEL_COLORS[l] }}><b>{list.filter((c) => c.level === l).length}</b><span>{l.toLowerCase()}</span></div>
        ))}
      </div>
      <button className="btn danger wide" disabled={busy || pending.length === 0} onClick={blockAll}>
        <Icon name="block" size={14} /> Block all high-risk roads ({pending.length})
      </button>
      {msg && <p className="muted small" style={{ margin: 0 }}>{msg}</p>}
      <ErrorLine error={error} />
      <Section title={`Key corridors (${list.length})`} right={<span className="muted small">rain · rivers · elevation · water · history</span>}>
        {list.length === 0 && (
          <Empty>The 14 AI-rated corridors are Chennai roads, rated in Chennai scenarios (Michaung, Fengal) and in live mode.
            {scenario?.short ? ` In ${scenario.short}, mark roads with the Mark road tool.` : ''}</Empty>
        )}
        {list.map((c) => {
          const isSel = selected?.layer === 'risk' && selected.id === c.id
          return (
            <div key={c.id} className={`card ${isSel ? 'selected' : ''}`}>
              <div className="card-head">
                <div className="grow" style={{ cursor: 'pointer' }} onClick={() => onSelect({ layer: 'risk', id: c.id })}>
                  <div className="card-title">{c.name}</div>
                  <div className="card-sub">{c.area}</div>
                </div>
                <Level level={c.level} score={c.score} />
              </div>
              <div className="tags">{c.reasons.slice(0, 4).map((r) => <span key={r} className="tag">{r}</span>)}</div>
              <div className="card-actions">
                <button className="btn sm" onClick={() => { onSelect({ layer: 'risk', id: c.id }); onFly({ kind: 'bounds', bounds: bboxOf(c.line.coordinates) }) }}>
                  <Icon name="locate" size={13} /> Locate
                </button>
                {c.block_id ? <Badge tone="blue"><Icon name="check" size={12} /> Blocked</Badge> : (
                  <button className="btn sm danger-soft" disabled={busy} onClick={() => run(() => api('POST', `/api/roads/risk/${c.id}/block`))}>
                    <Icon name="block" size={13} /> Block road
                  </button>
                )}
              </div>
            </div>
          )
        })}
      </Section>
      <Section title={`Active road blocks (${active.length})`}>
        {active.length === 0 && <Empty>No blocked or flooded roads.</Empty>}
        {active.map((r) => (
          <div key={r.id} className="card">
            <div className="card-head">
              <Badge tone={r.status === 'flooded' ? 'blue' : r.status === 'risky' ? 'amber' : 'red'}>{r.status.toUpperCase()}</Badge>
              <div className="grow" style={{ cursor: 'pointer' }} onClick={() => onSelect({ layer: 'roads', id: r.id })}>
                <div className="card-title">{r.road_name || `Road #${r.id}`} <span className="muted small">· {r.cause ? r.cause.replace('_', ' ') : r.source}</span></div>
                <div className="card-sub">{r.note || 'No note'}</div>
              </div>
              <button className="btn sm green-soft" disabled={busy} onClick={() => run(() => api('PATCH', `/api/roads/${r.id}?status=cleared`))}>Clear</button>
            </div>
          </div>
        ))}
      </Section>
    </>
  )
}

// ---------- SMS & IoT sensors ----------

const SMS_ICON = { HELP: 'alert', SAFE: 'check', SHELTER: 'shelter', STATUS: 'message', PING: 'locate', UNKNOWN: 'message' }
const SMS_TONE = { HELP: 'red', SAFE: 'green', SHELTER: 'blue', STATUS: 'neutral', PING: 'blue', UNKNOWN: 'neutral' }
const PRESETS = ['HELP water rising, 2 elderly', 'SAFE', 'SHELTER 600042', 'STATUS']

function SendSms({ refresh }) {
  const [phone, setPhone] = useState('9840012345')
  const [body, setBody] = useState('SHELTER 600042')
  const [reply, setReply] = useState(null)
  const { busy, error, run } = useAction(refresh)
  const send = () => run(async () => setReply(await api('POST', '/api/ops/demo/sms', { from_number: phone, body })))
  return (
    <div className="card">
      <div className="card-head"><Icon name="message" size={15} /><div className="grow card-title">Send demo SMS (feature phone)</div></div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); send() }}>
        <input className="input mono" style={{ flex: '0 0 116px' }} value={phone} aria-label="From number" onChange={(e) => setPhone(e.target.value.replace(/[^\d+ ]/g, ''))} />
        <input className="input" value={body} aria-label="Message" onChange={(e) => setBody(e.target.value)} />
        <button className="btn primary sm" disabled={busy || !phone || !body}><Icon name="send" size={13} /> Send</button>
      </form>
      <div className="chips">{PRESETS.map((p) => <button key={p} className="chip" onClick={() => setBody(p)}>{p}</button>)}</div>
      {reply && <p className="small" style={{ margin: 0 }}><Badge tone={SMS_TONE[reply.kind]}>{reply.kind}</Badge> Reply: {reply.reply || '(none: location pings get no reply)'}</p>}
      <ErrorLine error={error} />
    </div>
  )
}

export function FeedTab({ sensors, feed, locked, refresh, onSelect }) {
  const { busy, error, run } = useAction(refresh)
  if (locked) return <LockNote what="incoming SMS and sensor controls" />
  const nodes = sensors || []
  const items = feed || []
  const demo = (water_cm) => run(() => api('POST', '/api/ops/demo/sensor', { water_cm }))
  return (
    <>
      <Section title={`IoT flood sensors (${nodes.length})`} right={(
        <>
          <button className="btn sm danger-soft" disabled={busy} onClick={() => demo(45)} title="Demo node on Velachery Main Rd: 45 cm reading">Simulate spike</button>
          <button className="btn sm" disabled={busy} onClick={() => demo(5)}>Reset</button>
        </>
      )}>
        <ErrorLine error={error} />
        {nodes.length === 0 && <Empty>No sensor nodes yet. “Simulate spike” creates a demo ESP32 + LoRa node on Velachery Main Rd.</Empty>}
        {nodes.map((n) => {
          const over = n.water_cm != null && n.water_cm >= n.threshold_cm
          return (
            <div key={n.id} className="card" style={{ cursor: 'pointer' }} onClick={() => onSelect({ layer: 'sensors', id: n.id })}>
              <div className="card-head">
                <Icon name="sensor" size={16} />
                <div className="grow"><div className="card-title">{n.id} · {n.name}</div>
                  <div className="card-sub">last reading {timeIST(n.at)} · {n.battery_v ?? '-'} V · RSSI {n.rssi ?? '-'}</div></div>
                <Badge tone={n.road_status === 'flooded' ? 'blue' : 'green'}>{n.road_status === 'flooded' ? 'FLOODED' : 'OK'}</Badge>
              </div>
              <Bar value={(n.water_cm || 0) / (n.threshold_cm * 1.5)} tone={over ? 'red' : 'blue'} marker={1 / 1.5} />
              <div className="card-sub num">Water {n.water_cm ?? '-'} cm · threshold {n.threshold_cm} cm (road blocked above, cleared below {Math.round(n.threshold_cm * 0.7)} cm)</div>
            </div>
          )
        })}
      </Section>
      <Section title="Incoming SMS">
        <SendSms refresh={refresh} />
        {items.filter((i) => i.type === 'sms').length === 0 && <Empty>No SMS yet at this replay time.</Empty>}
        {items.map((i) => i.type === 'sms' ? (
          <div key={i.id} className={`feed-item ${i.kind}`}>
            <div className="feed-head">
              <span><Badge tone={SMS_TONE[i.kind]}><Icon name={SMS_ICON[i.kind] || 'message'} size={11} />{i.kind === 'PING' ? 'SS PING' : i.kind}</Badge>
                <span className="mono">{i.phone}</span></span>
              <span className="muted mono">{timeIST(i.at)}</span>
            </div>
            <div className="feed-body">“{i.body}”</div>
            {i.reply && <div className="feed-reply">↳ {i.reply}</div>}
          </div>
        ) : (
          <div key={i.id} className={`feed-item sensor ${i.over ? 'over' : ''}`}>
            <div className="feed-head">
              <span><Badge tone={i.over ? 'blue' : 'neutral'}><Icon name="sensor" size={11} />SENSOR</Badge> <b>{i.node_id}</b></span>
              <span className="muted mono">{timeIST(i.at)}</span>
            </div>
            <div className="feed-body num">Water {Math.round(i.water_cm)} cm{i.threshold_cm != null ? ` / ${i.threshold_cm} cm` : ''}{i.over ? ' · road flooded' : ''}</div>
          </div>
        ))}
      </Section>
    </>
  )
}
