// Right-dock operations tabs: Rescue, Shelters, Road risk, SMS & sensors.
import GroupAssign from './GroupAssign'
import { useEffect, useState } from 'react'
import { LEVEL_COLORS, REPORT_LABEL, api, lowSupplies, shelterFill, shelterTone, timeIST } from './api'
import { NeedsBadges, scoreClass } from './Inspector'
import { ACTIVE, TaskLifecycle, TeamsPanel } from './Rescue'
import { PlanCard, RescueStats, WaitChip, useRedAlert } from './Dispatch'
import { PrivacyPanel } from './Privacy'
import { ShelterOpsCard } from './ShelterOps'
import { BroadcastPanel } from './Broadcast'
import { Badge, Bar, ConfirmButton, Empty, ErrorLine, Icon, Level, Section, useAction } from './ui'

export function LockNote({ what }) {
  return <div className="lock-note"><Icon name="lock" size={16} /> Unlock official access to see {what}.</div>
}

const bboxOf = (coords) => [[Math.min(...coords.map((p) => p[0])), Math.min(...coords.map((p) => p[1]))],
  [Math.max(...coords.map((p) => p[0])), Math.max(...coords.map((p) => p[1]))]]

// ---------- rescue ----------

const FILTERS = [
  ['all', 'All'],
  ['waiting', 'Waiting for a team'],
  ['confirm', 'Waiting for the person'],
  ['zones', 'Zone sweeps'],
  ['sos', 'SOS priority'],
  ['outage', 'Outage clusters'],
  ['dispatched', 'Dispatched'],
  ['callbacks', 'SMS call-backs'],
]

function TaskCard({ t, teams, refresh, onPick, onFly, selected, ticked, onTick }) {
  const [teamId, setTeamId] = useState('')
  const { busy, error, run } = useAction(refresh)
  const cls = scoreClass(t)
  const free = (teams || []).filter((x) => x.status !== 'off_duty' && x.status !== 'sos')
  return (
    <div className={`card ${selected ? 'selected' : ''} ${ticked ? 'ticked' : ''} ${ACTIVE.has(t.status) ? '' : 'finished'}`}>
      <div className="card-head">
        {onTick && ACTIVE.has(t.status) && (
          <label className="tick" title="Select for a group assignment" onClick={(e) => e.stopPropagation()}>
            <input type="checkbox" checked={!!ticked} onChange={onTick} />
          </label>
        )}
        <span className={`score ${cls}`}>{Math.round(t.priority)}<small>{cls.toUpperCase()}</small></span>
        <div className="grow" onClick={onPick} style={{ cursor: 'pointer' }}>
          <div className="card-title">{t.kind === 'zone' ? `Zone sweep #${t.id}` : `Task #${t.id}`} <WaitChip t={t} />
            <span className="muted small"> · {t.people.map((p) => p.name).filter(Boolean).slice(0, 2).join(', ')}{t.people.length > 2 ? ` +${t.people.length - 2}` : ''}</span></div>
          <div className="card-sub num">{t.people.length} {t.people.length === 1 ? 'person' : 'people'} · {t.households} household{t.households === 1 ? '' : 's'}
            {t.kind === 'zone' ? ` · ${t.teams} team${t.teams > 1 ? 's' : ''} suggested` : ''}</div>
        </div>
      </div>
      <div className="tags">
        {t.kind === 'zone' && <span className="tag red">Inside a hazard zone</span>}
        {t.outage_area && <span className="tag amber">Outage cluster</span>}
        {t.reasons.slice(0, 3).map((r) => <span key={r} className={`tag ${r.startsWith('SOS') ? 'red' : ''}`}>{r}</span>)}
      </div>
      <TaskLifecycle t={t} teams={teams} refresh={refresh} compact />
      <div className="card-actions">
        <button className="btn sm" onClick={onFly}><Icon name="locate" size={13} /> Locate</button>
        {t.status === 'open' && (
          <>
            <select className="input" style={{ maxWidth: 150 }} value={teamId} onChange={(e) => setTeamId(e.target.value)}>
              <option value="">Team…</option>
              {free.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
            </select>
            <button className="btn sm primary" disabled={busy || !teamId}
                    onClick={() => run(() => api('POST', `/api/ops/rescue-tasks/${t.id}/act`, { team_id: Number(teamId) }))}>
              <Icon name="users" size={13} /> Assign</button>
          </>
        )}
        <button className="btn sm" onClick={onPick}>{ACTIVE.has(t.status) ? 'Open: thread, actions' : 'Details'}</button>
      </div>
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

export function RescueTab({ tasks, teams, callbacks, emergency, locked, scenario, refresh, onSelect, onFly, selected, onAreaTool }) {
  const [filter, setFilter] = useState('all')
  const [ticked, setTicked] = useState([])
  const [sort, setSort] = useState('priority')
  useRedAlert(tasks)
  const ops = useAction(refresh)
  const [msg, setMsg] = useState(null)
  if (locked) return <LockNote what="the rescue queue and SOS call-backs" />
  if (!emergency) return <Empty>No active emergency. Declare one from the top bar to start rescue operations.</Empty>
  const list = tasks || []
  const cbs = callbacks || []
  const count = {
    all: list.length,
    waiting: list.filter((t) => t.status === 'open').length,
    confirm: list.filter((t) => t.status === 'awaiting_confirm' || t.status === 'searching').length,
    zones: list.filter((t) => t.kind === 'zone').length,
    sos: list.filter((t) => scoreClass(t) === 'sos').length,
    outage: list.filter((t) => t.outage_area).length,
    dispatched: list.filter((t) => t.status !== 'open' && ACTIVE.has(t.status)).length,
    callbacks: cbs.length,
  }
  const shown0 = list.filter((t) => filter === 'all' || (filter === 'zones' && t.kind === 'zone') || (filter === 'sos' && scoreClass(t) === 'sos') ||
    (filter === 'outage' && t.outage_area) || (filter === 'dispatched' && t.status !== 'open' && ACTIVE.has(t.status)) ||
    (filter === 'waiting' && t.status === 'open') || (filter === 'confirm' && (t.status === 'awaiting_confirm' || t.status === 'searching')))
  const shown = sort === 'waiting' ? [...shown0].sort((a, b) => (ACTIVE.has(b.status) - ACTIVE.has(a.status)) || (b.waited_min || 0) - (a.waited_min || 0)) : shown0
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
        {onAreaTool && <button className="btn sm" onClick={onAreaTool} title="Draw a circle on the map around a locality's SOS calls"><Icon name="target" size={13} /> Select SOS area</button>}
        {msg && <span className="muted small">{msg}</span>}
      </div>
      <ErrorLine error={ops.error} />
      <RescueStats tick={list.map((t) => `${t.id}${t.status}`).join()} />
      {filter !== 'callbacks' && <PlanCard tasks={list} refresh={refresh} onPick={(id) => onSelect({ layer: 'tasks', id })} />}
      {(filter === 'all' || filter === 'callbacks') && cbs.length > 0 && (
        <Section title={`SMS call-backs · no GPS (${cbs.length})`}>
          {cbs.map((c) => <CallbackCard key={c.id} c={c} refresh={refresh} />)}
        </Section>
      )}
      {filter !== 'callbacks' && (
        <Section title={`Rescue tasks (${shown.length})`} right={
          <div className="seg small">
            {[['priority', 'Priority'], ['waiting', 'Waiting longest']].map(([k, l]) => (
              <button key={k} className={sort === k ? 'on' : ''} onClick={() => setSort(k)}>{l}</button>))}
          </div>}>
          {shown.length === 0 && (
            <Empty>{list.length === 0 && scenario && !scenario.tactical
              ? 'No simulated citizens in this replay. The full stranded-person rescue simulation runs in Cyclone Michaung (Dec 2023).'
              : 'No tasks in this view.'}</Empty>
          )}
          {shown.map((t) => (
            <TaskCard key={t.id} t={t} teams={teams} refresh={refresh} selected={selected?.layer === 'tasks' && String(selected.id) === String(t.id)}
                      ticked={ticked.includes(t.id)} onTick={() => setTicked((v) => (v.includes(t.id) ? v.filter((x) => x !== t.id) : [...v, t.id]))}
                      onPick={() => onSelect({ layer: 'tasks', id: t.id })}
                      onFly={() => { onSelect({ layer: 'tasks', id: t.id }); onFly({ kind: 'point', lat: t.lat, lon: t.lon, zoom: 15 }) }} />
          ))}
        </Section>
      )}
      {filter === 'callbacks' && cbs.length === 0 && <Empty>No feature-phone HELP messages waiting for a call-back.</Empty>}
      <TeamsPanel teams={teams} refresh={refresh} onFly={onFly} />
      {ticked.length > 0 && (
        <div className="group-dock">
          <GroupAssign ids={ticked} refresh={refresh} onClear={() => setTicked([])} onDone={(text) => { setTicked([]); setMsg(text) }} />
        </div>
      )}
    </>
  )
}

// ---------- shelters ----------

const SHELTER_FILTERS = [
  ['all', 'All', (s) => s.status !== 'closed'],
  ['open', 'Open', (s) => s.status === 'open'],
  ['filling', 'Filling >80%', (s) => s.status === 'open' && shelterFill(s) > 0.8],
  ['low', 'Low supplies', (s) => lowSupplies(s).length > 0],
  ['closed', 'Closed', (s) => s.status === 'closed'],
]

export function SheltersTab({ shelters, scenario, emergency, onDeploy, refresh, onSelect, onFly, selected }) {
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState('all')
  const ops = useAction(refresh)
  const [msg, setMsg] = useState(null)
  const list = shelters || []
  const open = list.filter((s) => s.status === 'open')
  const KIND_TXT = { official: 'Official', building: 'Opened building', camp: 'Relief camp' }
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
      {scenario?.id === 'michaung_2023' && <p className="muted small" style={{ margin: 0 }}>
        Demo shelter set for the replay: real schools and halls at approximate locations and capacities, not the district's official list.</p>}
      {emergency && <ShelterOpsCard onPick={(id) => onSelect({ layer: 'shelters', id })} />}
      <div className="row">
        <div className="input row" style={{ gap: 6, padding: '0 8px' }}>
          <Icon name="search" size={14} />
          <input style={{ border: 'none', outline: 'none', flex: 1, minWidth: 0 }} value={q} placeholder="Search name or pincode" onChange={(e) => setQ(e.target.value)} />
        </div>
        {emergency && (
          <button className="btn sm" disabled={ops.busy} title="Allocation re-runs by itself after every change; this forces a run now"
                  onClick={() => ops.run(async () => { const r = await api('POST', '/api/ops/allocate'); setMsg(`${r.people} people placed · ${r.unassigned} households without a shelter · ${r.moved.length} moved`) })}>
            <Icon name="refresh" size={13} /> Re-run allocation
          </button>
        )}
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
                <div className="card-sub">{KIND_TXT[s.kind] || 'Shelter'} · Pincode <span className="mono">{s.pincode || '-'}</span>{s.hazard >= 0.4 && <span style={{ color: 'var(--amber)' }}> · in hazard zone</span>}</div>
              </div>
              {s.status === 'closed' ? <Badge tone="red">CLOSED</Badge>
                : s.status === 'standby' ? (
                  <button className="btn sm green-soft" disabled={ops.busy} title="Open this official shelter for the emergency"
                          onClick={() => ops.run(() => api('PATCH', `/api/shelters/${s.id}`, { status: 'open' }))}>Open</button>
                ) : <span className="num small"><b>{s.assigned}</b>/{s.capacity}</span>}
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
/**
 * Route changes, ONE card per household (its newest change; older ones fold out), with a search by
 * name, mobile number or family code and a filter by what happened, so hundreds stay readable.
 */
export function Reroutes({ changes, onRoute, onFly, highlight, filterBlock }) {
  const [q, setQ] = useState('')
  const [kind, setKind] = useState('all')
  const [open, setOpen] = useState(null)              // unit_key whose history is folded out
  const [shown, setShown] = useState(25)
  const list = (changes || []).filter((c) => !filterBlock || c.road_block_id === filterBlock)
  if (!list.length) return filterBlock ? <p className="muted small" style={{ margin: 0 }}>No household was using this road.</p> : null
  const households = []
  const byUnit = new Map()
  for (const c of list) {                              // newest first from the API
    if (!byUnit.has(c.unit_key)) { byUnit.set(c.unit_key, []); households.push(c.unit_key) }
    byUnit.get(c.unit_key).push(c)
  }
  const needle = q.trim().toLowerCase()
  const digits = needle.replace(/\D/g, '')
  const match = (c) => !needle || c.names.some((n) => (n || '').toLowerCase().includes(needle))
    || (digits.length >= 3 && (c.all_phones || c.phones).some((p) => (p || '').includes(digits)))
    || (c.family_code || '').toLowerCase() === needle || c.unit_key === needle
  const rows = households.map((k) => byUnit.get(k)).filter((h) => match(h[0]) && (kind === 'all' || h[0].kind === kind))
  const people = households.reduce((a, k) => a + byUnit.get(k)[0].people, 0)
  const count = (k) => households.filter((u) => byUnit.get(u)[0].kind === k).length
  return (
    <Section title={`Rerouted households · ${households.length} (${people} people)`} right={<span className="muted small">pushed to phones · SMS for no-data</span>}>
      <div className="input row" style={{ gap: 6, padding: '0 8px' }}>
        <Icon name="search" size={14} />
        <input style={{ border: 'none', outline: 'none', flex: 1, minWidth: 0 }} value={q} placeholder="Name, mobile number or family code"
               onChange={(e) => { setQ(e.target.value); setShown(25) }} />
      </div>
      <div className="chips">
        {[['all', 'All', households.length], ['reassigned', KIND_LABEL.reassigned, count('reassigned')], ['reroute', KIND_LABEL.reroute, count('reroute')],
          ['no_route', KIND_LABEL.no_route, count('no_route')]].filter(([k, , n]) => k === 'all' || n).map(([k, label, n]) => (
          <button key={k} className={`chip ${kind === k ? 'on' : ''}`} onClick={() => setKind(k)}>{label} <span className="num">{n}</span></button>
        ))}
      </div>
      {rows.length === 0 && <Empty>No household matches.</Empty>}
      {rows.slice(0, shown).map((h) => {
        const c = h[0]
        const on = highlight && c.route && highlight === c.route
        const folded = open !== c.unit_key
        return (
          <div key={c.unit_key} className={`card ${on ? 'selected' : ''}`}>
            <div className="card-head">
              <Badge tone={KIND_TONE[c.kind]}>{KIND_LABEL[c.kind]}</Badge>
              <div className="grow">
                <div className="card-title">{c.names.join(', ') || c.unit_key} <span className="muted small">· {c.people} {c.people === 1 ? 'person' : 'people'}{c.family_code ? ` · family ${c.family_code}` : ''}</span></div>
                <div className="card-sub num">{c.old_shelter && c.old_shelter !== c.new_shelter ? `${c.old_shelter.replace('DEMO ', '')} → ` : ''}
                  {(c.new_shelter || 'no shelter').replace('DEMO ', '')} · {c.old_m ? `${(c.old_m / 1000).toFixed(1)} → ` : ''}{c.new_m ? `${(c.new_m / 1000).toFixed(1)} km` : '—'} · {timeIST(c.at)}</div>
              </div>
            </div>
            <div className="feed-reply">“{c.message}”</div>
            {c.phones.length > 0 && <div className="card-sub">SMS queued to {c.phones.join(', ')}</div>}
            <div className="card-actions">
              {c.route && (
                <button className="btn sm" onClick={() => {
                  onRoute(on ? null : c.route)
                  if (!on) onFly({ kind: 'bounds', bounds: bboxOf(c.route.coordinates) })
                }}><Icon name="route" size={13} /> {on ? 'Hide route' : 'Show route'}</button>
              )}
              {h.length > 1 && <button className="link" onClick={() => setOpen(folded ? c.unit_key : null)}>{folded ? `${h.length - 1} earlier change${h.length > 2 ? 's' : ''}` : 'hide history'}</button>}
            </div>
            {!folded && h.slice(1).map((x) => (
              <div key={x.id} className="card-sub" style={{ borderTop: '1px solid var(--line)', paddingTop: 4 }}>
                <b>{timeIST(x.at)}</b> · {KIND_LABEL[x.kind]}: {x.reason}
              </div>
            ))}
          </div>
        )
      })}
      {rows.length > shown && <button className="btn sm" onClick={() => setShown(shown + 50)}>Show {Math.min(50, rows.length - shown)} more of {rows.length - shown}</button>}
    </Section>
  )
}

export function RoadsTab({ risk, roads, scenario, changes, onRoute, highlight, refresh, onSelect, onFly, selected }) {
  const { busy, error, run } = useAction(refresh)
  const [msg, setMsg] = useState(null)
  const list = risk?.corridors || []
  const pending = list.filter((c) => (c.level === 'HIGH' || c.level === 'SEVERE') && !c.block_id)
  const blockAll = () => run(async () => {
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
      <ConfirmButton className="btn danger wide" disabled={busy || pending.length === 0} onConfirm={blockAll}
                     confirmLabel={`Confirm: mark ${pending.length} road(s) flooded and reroute`}>
        <Icon name="block" size={14} /> Block all high-risk roads ({pending.length})
      </ConfirmButton>
      {msg && <p className="muted small" style={{ margin: 0 }}>{msg}</p>}
      <ErrorLine error={error} />
      <Section title={`Key corridors (${list.length})`} right={<span className="muted small">rain · rivers · elevation · water · history</span>}>
        {list.length === 0 && (
          <Empty>AI-rated corridors are key roads of each disaster's area (Chennai, Puducherry - Cuddalore, Wayanad,
            Dibrugarh, Bhadrak - Chandbali), rated once an emergency is declared over them.
            {scenario?.short ? ` Any other road: the Mark road tool.` : ''}</Empty>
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

/** Is the SMS gateway phone connected (it polls the outbox every few seconds)? */
function GatewayLine() {
  const [g, setG] = useState(null)
  useEffect(() => {
    let on = true
    const load = () => api('GET', '/api/ops/gateway-status').then((r) => on && setG(r)).catch(() => {})
    load()
    const t = setInterval(load, 5000)
    return () => { on = false; clearInterval(t) }
  }, [])
  if (!g) return null
  const max = Math.max(1, ...(g.hours || []).map((h) => h.sent + h.failed))
  return (
    <div className="stack" style={{ gap: 4 }}>
      <div className={g.online ? 'route-line' : 'warn-line'}>
        <Icon name="sms" size={14} />
        <span style={{ flex: 1 }}><b>SMS gateway {g.online ? 'online' : 'offline'}</b>{g.online ? '' : g.last_poll_s !== null ? ` · last seen ${Math.round(g.last_poll_s / 60)} min ago` : ' · not connected yet'}
          {' '}· {g.inbound} in · {g.sent} sent{g.failed ? ` · ${g.failed} failed` : ''} · {g.queued} queued
          {g.oldest_queued_min ? ` (oldest ${g.oldest_queued_min} min)` : ''}{g.allow_list ? ' · allow-list on' : ''}</span>
        {(g.hours || []).length > 0 && (
          <span className="gw-bars" title="Texts sent (and failed) per hour, last 6 h">
            {g.hours.map((h) => <i key={h.hour} style={{ height: `${Math.round(100 * (h.sent + h.failed) / max)}%` }} className={h.failed ? 'bad' : ''} />)}
          </span>
        )}
      </div>
      {(g.phones || []).map((p) => (
        <div key={p.id} className="small muted" style={{ paddingLeft: 22 }}>
          Gateway phone {p.id}: battery {p.battery ?? '?'} %{p.charging ? ' (charging)' : ''} · signal {p.signal ?? '?'}/4{p.operator ? ` · ${p.operator}` : ''} · {p.seen_s} s ago
        </div>
      ))}
      {(g.failure_reasons || []).length > 0 && <div className="small muted" style={{ paddingLeft: 22 }}>Failures: {g.failure_reasons.map((f) => `${f.error} (${f.count})`).join(' · ')}</div>}
      {(g.hints || []).map((h) => <div key={h} className="small" style={{ paddingLeft: 22, color: '#B54708' }}><Icon name="alert" size={12} /> {h}</div>)}
    </div>
  )
}

export function FeedTab({ sensors, feed, reports, hazards, shelters, emergency, locked, refresh, onSelect }) {
  const { busy, error, run } = useAction(refresh)
  if (locked) return <LockNote what="incoming SMS and sensor controls" />
  const nodes = sensors || []
  const items = (feed || []).filter((i) => i.type === 'sms' || i.type === 'sensor')
  const reps = reports || []
  const demo = (water_cm) => run(() => api('POST', '/api/ops/demo/sensor', { water_cm }))
  return (
    <>
      {emergency && <a className="btn sm" href="/report" target="_blank" rel="noreferrer"><Icon name="flag" size={13} /> Situation report (print / PDF / CSV)</a>}
      <GatewayLine />
      {emergency && <BroadcastPanel hazards={hazards} shelters={shelters} />}
      <Section title={`Citizen reports (${reps.length})`}>
        {reps.length === 0 && <Empty>No open reports. People report flooded roads, landslides, fallen trees and trapped people from the app (by data or SMS).</Empty>}
        {reps.map((r) => (
          <div key={r.id} className="card" style={{ cursor: 'pointer' }} onClick={() => onSelect({ layer: 'reports', id: r.id })}>
            <div className="card-head">
              <Icon name="alert" size={16} />
              <div className="grow"><div className="card-title">{REPORT_LABEL[r.kind] || r.kind}{r.people ? ` · ${r.people} people` : ''}</div>
                <div className="card-sub">{timeIST(r.at)} · {r.name || `citizen #${r.citizen_id}`}{r.note ? ` · “${r.note}”` : ''}</div></div>
              <Badge tone={r.status === 'new' ? 'amber' : 'violet'}>{r.status.toUpperCase()}</Badge>
            </div>
            <div className="row" onClick={(e) => e.stopPropagation()}>
              <button className="btn sm danger-soft" disabled={busy} onClick={() => run(() => api('POST', `/api/ops/reports/${r.id}/block`))}>Make road block</button>
              {r.status === 'new' && <button className="btn sm" disabled={busy} onClick={() => run(() => api('POST', `/api/ops/reports/${r.id}/verify`))}>Verify</button>}
              <button className="btn sm" disabled={busy} onClick={() => run(() => api('POST', `/api/ops/reports/${r.id}/dismiss`))}>Dismiss</button>
            </div>
          </div>
        ))}
      </Section>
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
            {i.means && <div className="feed-means"><Icon name="sms" size={11} /> {i.means}</div>}
            {i.reply && <div className="feed-reply">↳ {i.reply}</div>}
            {i.reply_means && <div className="feed-means reply">↳ {i.reply_means}</div>}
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
      <OutboxList tick={items.length} />
      <PrivacyPanel />
    </>
  )
}

const OUT_TONE = { sent: 'green', sending: 'blue', queued: 'neutral', sim: 'violet', blocked: 'amber', expired: 'neutral', failed: 'red' }
const OUT_LABEL = { sim: 'SIMULATED', blocked: 'NOT ALLOWED' }

/** Texts the command center sends (route changes, alerts, rescue updates, receipts by the gateway path). */
function OutboxList({ tick }) {
  const [rows, setRows] = useState(null)
  useEffect(() => {
    let on = true
    const load = () => api('GET', '/api/ops/sms-outbox?limit=30').then((x) => on && setRows(x)).catch(() => {})
    load()
    const id = setInterval(load, 10000)
    return () => { on = false; clearInterval(id) }
  }, [tick])
  if (!rows) return null
  return (
    <Section title={`Outgoing SMS (${rows.length})`}>
      {rows.length === 0 && <Empty>Nothing sent yet. Route changes, emergency alerts and rescue updates go out here for phones without data.</Empty>}
      {rows.map((o) => (
        <div key={o.id} className="feed-item out">
          <div className="feed-head">
            <span><Badge tone={OUT_TONE[o.status] || 'neutral'}>{OUT_LABEL[o.status] || o.status.toUpperCase()}</Badge> <span className="mono">{o.phone}</span></span>
            <span className="muted mono">{timeIST(o.at)}</span>
          </div>
          <div className="feed-body">“{o.body}”</div>
          {o.means && <div className="feed-means"><Icon name="sms" size={11} /> {o.means}</div>}
        </div>
      ))}
    </Section>
  )
}
