// Shelter & hospital directory: boundary-first shelter planning, India-wide search,
// official-list CSV import and the facility inspector card.
import { useEffect, useState } from 'react'
import { api } from './api'
import { Badge, ConfirmButton, Empty, ErrorLine, Icon, Section, useAction } from './ui'

export const KIND_LABEL = {
  hospital: 'Hospital', clinic: 'Clinic', school: 'School', college: 'College', community_hall: 'Community hall',
  marriage_hall: 'Marriage / event hall', worship: 'Place of worship', cyclone_shelter: 'Cyclone / flood shelter',
  relief_centre: 'Relief centre', other: 'Other',
}
const CANDIDATE_KINDS = [['cyclone_shelter', 'Cyclone shelters'], ['school', 'Schools'], ['college', 'Colleges'],
  ['community_hall', 'Community halls'], ['marriage_hall', 'Marriage halls'], ['worship', 'Places of worship']]
const fmt = (n) => (n ?? 0).toLocaleString('en-IN')

function FacilityRow({ f, onFly, onSelect, run, busy }) {
  const hosp = f.kind === 'hospital' || f.kind === 'clinic'
  return (
    <div className="card">
      <div className="card-head">
        <div className="grow" style={{ cursor: 'pointer' }} onClick={() => onSelect({ layer: 'facilities', id: f.id, obj: f })}>
          <div className="card-title">{f.name}</div>
          <div className="card-sub">{KIND_LABEL[f.kind]}{f.pincode ? ` · ${f.pincode}` : ''}{f.district ? ` · ${f.district}` : ''}
            {f.hazard >= 0.4 ? <span style={{ color: 'var(--amber)' }}> · in hazard zone</span> : ''}</div>
        </div>
        {f.designated && <Badge tone="green">OFFICIAL</Badge>}
        <span className="num small">{f.capacity ? `${fmt(f.capacity)} ${hosp ? 'beds' : 'ppl'}` : '—'}</span>
      </div>
      <div className="card-actions">
        <button className="btn sm" onClick={() => onFly({ kind: 'point', lat: f.lat, lon: f.lon, zoom: 16 })}><Icon name="locate" size={13} /> Locate</button>
        {!hosp && (f.shelter_id ? <Badge tone="blue"><Icon name="check" size={12} /> Shelter {f.shelter_status}</Badge> : (
          <button className="btn sm primary" disabled={busy} onClick={() => run(() => api('POST', '/api/facilities/activate', { ids: [f.id], skip_hazard: false }))}>
            <Icon name="shelter" size={13} /> Activate as shelter
          </button>
        ))}
      </div>
    </div>
  )
}

/**
 * Step 2 after declaring: the area's FIXED official shelters (switch each, or open all), relief
 * camps, and how well people are covered. Buildings from the directory are below it.
 */
function OfficialShelters({ emergency, refresh, onFly, onTool, tick }) {
  const [plan, setPlan] = useState(null)
  const load = () => api('GET', '/api/ops/shelter-plan').then(setPlan).catch(() => setPlan(null))
  const { busy, error, run } = useAction(async () => { refresh(); load() })
  const [msg, setMsg] = useState(null)
  useEffect(() => { load() }, [emergency?.id, tick]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!plan) return null
  const standby = plan.official.filter((s) => s.status === 'standby')
  const p = plan.people
  const toggle = (s) => run(() => api('PATCH', `/api/shelters/${s.id}`, { status: s.status === 'open' ? 'standby' : 'open' }))
  return (
    <Section title="1 · Official shelters in this area" right={<button className="link" onClick={load}>refresh</button>}>
      <div className="summary">
        <div style={{ borderTopColor: 'var(--green)' }}><b>{plan.open.shelters}</b><span>open now</span></div>
        <div><b>{fmt(plan.open.places)}</b><span>places</span></div>
        <div style={{ borderTopColor: 'var(--blue)' }}><b>{fmt(p.households_placed)}</b><span>households placed</span></div>
        <div style={{ borderTopColor: p.households_unplaced ? 'var(--red)' : 'var(--green)' }}><b>{fmt(p.households_unplaced)}</b><span>not placed</span></div>
      </div>
      <p className="muted small" style={{ margin: 0 }}>
        {fmt(p.tracked)} people reporting inside the area · {fmt(p.households_far_2km)} households have a shelter more than 2 km away
        {' '}· open: {plan.open.by_kind.official} official, {plan.open.by_kind.building} buildings, {plan.open.by_kind.camp} relief camps.
      </p>
      {plan.official.length === 0 ? (
        <p className="muted small" style={{ margin: 0 }}>No fixed official shelters here yet. Open buildings below, or mark relief camps.</p>
      ) : (
        <ConfirmButton className="btn primary wide" disabled={busy || standby.length === 0}
                       confirmLabel={`Confirm: open ${standby.length} official shelters`}
                       onConfirm={() => run(async () => { const r = await api('POST', '/api/shelters/open-official'); setMsg(`${r.opened} opened (${fmt(r.places)} places). Allocation re-runs now.`) })}>
          <Icon name="shelter" size={14} /> {standby.length ? `Open all official shelters (${standby.length} on standby)` : 'All official shelters are open'}
        </ConfirmButton>
      )}
      <div className="row">
        <button className="btn sm" onClick={() => onTool?.('shelter')}><Icon name="plus" size={13} /> Pick buildings or mark a relief camp on the map</button>
      </div>
      {msg && <p className="small" style={{ margin: 0 }}>{msg}</p>}
      <ErrorLine error={error} />
      {plan.official.map((s) => (
        <div key={s.id} className="list-row" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <label className="switch" title={s.status === 'open' ? 'Open: click to put back on standby' : 'Standby: click to open'}>
            <input type="checkbox" checked={s.status === 'open'} disabled={busy} onChange={() => toggle(s)} />
            <span />
          </label>
          <div className="grow" style={{ minWidth: 0 }}>
            <div className="small" style={{ fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{s.name}</div>
            <div className="muted small">{fmt(s.capacity)} places{s.pincode ? ` · ${s.pincode}` : ''} · {s.status}</div>
          </div>
          <button className="btn sm" onClick={() => onFly({ kind: 'point', lat: s.lat, lon: s.lon, zoom: 15 })}><Icon name="locate" size={13} /></button>
        </div>
      ))}
    </Section>
  )
}

/** Boundary-first planning: what the emergency boundary contains, and one-click activation. */
export function ShelterPlan({ emergency, refresh, onFly, onSelect, tick, onTool }) {
  const [plan, setPlan] = useState(null)
  const [kinds, setKinds] = useState(['cyclone_shelter', 'school', 'college', 'community_hall'])
  const [count, setCount] = useState(25)
  const [msg, setMsg] = useState(null)
  const load = () => api('GET', '/api/facilities/in-zone?limit=400').then(setPlan).catch(() => setPlan(null))
  const { busy, error, run } = useAction(async () => { refresh(); load() })
  useEffect(() => { if (emergency) load() }, [emergency?.id, tick]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!emergency) return null
  const act = (body, what) => run(async () => {
    const r = await api('POST', '/api/facilities/activate', body)
    setMsg(`${what}: ${r.activated} activated${r.reopened ? `, ${r.reopened} reopened` : ''}${r.skipped_in_hazard ? `, ${r.skipped_in_hazard} skipped (inside a HIGH/SEVERE zone)` : ''}. Allocation re-runs now.`)
  })
  const c = plan?.counts || {}
  const candidates = (plan?.facilities || []).filter((f) => f.kind !== 'hospital' && f.kind !== 'clinic')
  const hospitals = (plan?.facilities || []).filter((f) => f.kind === 'hospital' || f.kind === 'clinic')
  return (
    <>
    <OfficialShelters emergency={emergency} refresh={refresh} onFly={onFly} onTool={onTool} tick={tick} />
    <Section title="2 · Buildings inside the boundary (from the directory)" right={<button className="link" onClick={load}>refresh</button>}>
      {!plan ? <Empty>Loading facilities in the boundary…</Empty> : (
        <>
          <div className="summary">
            <div style={{ borderTopColor: 'var(--green)' }}><b>{fmt(plan.designated)}</b><span>official list</span></div>
            <div style={{ borderTopColor: 'var(--blue)' }}><b>{fmt(Object.entries(c).filter(([k]) => k !== 'hospital' && k !== 'clinic').reduce((a, [, n]) => a + n, 0))}</b><span>candidates</span></div>
            <div><b>{fmt(plan.candidate_capacity)}</b><span>est. places</span></div>
            <div style={{ borderTopColor: 'var(--red)' }}><b>{fmt(plan.hospitals)}</b><span>hospitals</span></div>
          </div>
          <p className="muted small" style={{ margin: 0 }}>
            {Object.entries(c).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${fmt(n)} ${KIND_LABEL[k]?.toLowerCase() || k}`).join(' · ')}.
            {' '}Capacity is estimated from building floor area (3.5 m² a person) unless an official entered it.
          </p>
          <button className="btn primary wide" disabled={busy || !plan.designated} onClick={() => act({ designated: true }, 'Official list')}>
            <Icon name="shelter" size={14} /> Activate all on the official list ({fmt(plan.designated)})
          </button>
          <div className="card">
            <div className="card-title">Activate the largest candidates</div>
            <div className="chips">
              {CANDIDATE_KINDS.map(([k, label]) => (
                <button key={k} className={`chip ${kinds.includes(k) ? 'on' : ''}`}
                        onClick={() => setKinds(kinds.includes(k) ? kinds.filter((x) => x !== k) : [...kinds, k])}>{label} {fmt(c[k] || 0)}</button>
              ))}
            </div>
            <div className="row">
              <span className="small">Up to</span>
              <div className="seg">{[10, 25, 50, 100].map((n) => <button key={n} className={count === n ? 'on' : ''} onClick={() => setCount(n)}>{n}</button>)}</div>
              <button className="btn sm primary" disabled={busy || !kinds.length} onClick={() => act({ kinds, limit: count, min_capacity: 50 }, 'Candidates')}>Activate</button>
            </div>
            <p className="muted small" style={{ margin: 0 }}>Largest first; buildings inside HIGH/SEVERE hazard zones are skipped.</p>
          </div>
          {msg && <p className="small" style={{ margin: 0 }}>{msg}</p>}
          <ErrorLine error={error} />
          <Section title={`Candidates in the boundary (${fmt(candidates.length)}${plan.truncated ? '+' : ''})`}>
            {candidates.slice(0, 40).map((f) => <FacilityRow key={f.id} f={f} onFly={onFly} onSelect={onSelect} run={run} busy={busy} />)}
          </Section>
          {hospitals.length > 0 && (
            <Section title={`Hospitals in the boundary (${fmt(plan.hospitals)})`}>
              {hospitals.slice(0, 15).map((f) => <FacilityRow key={f.id} f={f} onFly={onFly} onSelect={onSelect} run={run} busy={busy} />)}
            </Section>
          )}
        </>
      )}
    </Section>
    </>
  )
}

/** India-wide directory search (name, address, district, pincode). */
export function Directory({ onFly, onSelect }) {
  const [q, setQ] = useState('')
  const [kind, setKind] = useState('')
  const [res, setRes] = useState(null)
  useEffect(() => {
    if (q.trim().length < 3) { setRes(null); return undefined }
    const t = setTimeout(() => api('GET', `/api/facilities/search?q=${encodeURIComponent(q.trim())}${kind ? `&kind=${kind}` : ''}&limit=40`)
      .then(setRes).catch(() => setRes([])), 300)
    return () => clearTimeout(t)
  }, [q, kind])
  return (
    <Section title="Directory: shelters & hospitals (South India + Odisha + Assam)">
      <div className="row">
        <div className="input row" style={{ gap: 6, padding: '0 8px' }}>
          <Icon name="search" size={14} />
          <input style={{ border: 'none', outline: 'none', flex: 1, minWidth: 0 }} value={q} placeholder="Name, area, district or pincode"
                 onChange={(e) => setQ(e.target.value)} />
        </div>
        <select className="input" style={{ flex: '0 0 130px' }} value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">All kinds</option>
          <option value="hospital,clinic">Hospitals</option>
          <option value="cyclone_shelter,relief_centre">Shelters / relief</option>
          <option value="school,college">Schools & colleges</option>
          <option value="community_hall,marriage_hall">Halls</option>
        </select>
      </div>
      {res && res.length === 0 && <Empty>Nothing found.</Empty>}
      {(res || []).map((f) => <FacilityRow key={f.id} f={f} onFly={onFly} onSelect={onSelect} run={() => {}} busy />)}
    </Section>
  )
}

/** Officials upload their district's fixed shelter list (CSV with name, lat, lon, capacity...). */
export function OfficialListImport({ refresh }) {
  const [list, setList] = useState('')
  const [msg, setMsg] = useState(null)
  const { busy, error, run } = useAction(refresh)
  const onFile = (file) => run(async () => {
    const text = await file.text()
    const [head, ...lines] = text.split(/\r?\n/).filter((l) => l.trim())
    const cols = head.split(',').map((h) => h.trim().toLowerCase())
    const col = (names) => cols.findIndex((c) => names.includes(c))
    const iName = col(['name', 'shelter', 'shelter_name']), iLat = col(['lat', 'latitude']), iLon = col(['lon', 'lng', 'longitude'])
    if (iName < 0 || iLat < 0 || iLon < 0) throw new Error('CSV needs name, lat and lon columns (capacity, kind, address, pincode optional)')
    const iCap = col(['capacity', 'persons']), iKind = col(['kind', 'type']), iAddr = col(['address', 'village', 'location']), iPin = col(['pincode', 'pin'])
    const name = list.trim() || file.name.replace(/\.csv$/i, '')
    const rows = lines.map((l) => l.split(',')).filter((v) => Number(v[iLat]) && Number(v[iLon])).map((v, k) => ({
      source: 'official', source_ref: `official:${name.slice(0, 30)}:${k}`, list_name: name.slice(0, 80), designated: true,
      name: (v[iName] || '').trim().slice(0, 160), lat: Number(v[iLat]), lon: Number(v[iLon]),
      kind: KIND_LABEL[(v[iKind] || '').trim()] ? v[iKind].trim() : 'cyclone_shelter',
      capacity: iCap >= 0 && Number(v[iCap]) ? Math.round(Number(v[iCap])) : null,
      capacity_basis: iCap >= 0 && Number(v[iCap]) ? 'official list' : '',
      address: iAddr >= 0 ? (v[iAddr] || '').trim().slice(0, 200) : '',
      pincode: iPin >= 0 && /^\d{6}$/.test((v[iPin] || '').trim()) ? v[iPin].trim() : null,
    }))
    if (!rows.length) throw new Error('No rows with valid coordinates')
    await api('POST', '/api/facilities/import', { facilities: rows })
    setMsg(`${rows.length} shelters imported as "${name}" (official list)`)
  })
  return (
    <Section title="Import an official shelter list">
      <p className="muted small" style={{ margin: 0 }}>District / state relief-centre lists with coordinates (CSV: name, lat, lon, capacity, kind, address, pincode).
        Re-importing the same list name updates it.</p>
      <div className="row">
        <input className="input" value={list} placeholder="List name, e.g. Kendrapara MCS 2024" onChange={(e) => setList(e.target.value)} />
        <label className="btn sm" style={{ cursor: 'pointer' }}><Icon name="plus" size={13} /> CSV
          <input type="file" accept=".csv,text/csv" style={{ display: 'none' }} disabled={busy}
                 onChange={(e) => e.target.files[0] && onFile(e.target.files[0])} />
        </label>
      </div>
      {msg && <p className="small" style={{ margin: 0 }}>{msg}</p>}
      <ErrorLine error={error} />
    </Section>
  )
}

export function FacilityBody({ f, busy, run }) {
  const [cap, setCap] = useState('')
  const hosp = f.kind === 'hospital' || f.kind === 'clinic'
  return (
    <>
      <div className="row">
        <Badge tone={hosp ? 'red' : f.designated ? 'green' : 'neutral'}>{KIND_LABEL[f.kind]}</Badge>
        {f.designated && <Badge tone="green">OFFICIAL LIST{f.list_name ? ` · ${f.list_name}` : ''}</Badge>}
        {f.emergency && <Badge tone="red">EMERGENCY DEPT</Badge>}
        <span className="muted small">{f.source === 'osm' ? 'OpenStreetMap' : f.source === 'manual' ? 'added by an official' : 'official list'}</span>
      </div>
      <div className="kv">
        <div><span>{hosp ? 'Beds' : 'Capacity'}</span><b>{f.capacity ? fmt(f.capacity) : '—'}</b></div>
        <div><span>Floor area</span><b>{f.area_m2 ? `${fmt(Math.round(f.area_m2))} m²` : '—'}</b></div>
        <div><span>Pincode</span><b className="mono">{f.pincode || '—'}</b></div>
      </div>
      {f.capacity_basis && <p className="muted small" style={{ margin: 0 }}>Capacity: {f.capacity_basis}</p>}
      {(f.address || f.district || f.phone) && <p className="small" style={{ margin: 0 }}>{[f.address, f.district, f.state].filter(Boolean).join(', ')}
        {f.phone ? <> · <a href={`tel:${f.phone}`}>{f.phone}</a></> : null}</p>}
      {f.hazard >= 0.4 && <div className="warn-line"><Icon name="alert" size={14} /> Inside a HIGH/SEVERE hazard zone.</div>}
      {!hosp && (
        <div className="row">
          {f.shelter_id ? <Badge tone="blue"><Icon name="check" size={12} /> Active shelter ({f.shelter_status})</Badge> : (
            <button className="btn sm primary" disabled={busy} onClick={() => run(() => api('POST', '/api/facilities/activate', { ids: [f.id], skip_hazard: false }))}>
              <Icon name="shelter" size={13} /> Activate as shelter
            </button>
          )}
          <button className="btn sm" disabled={busy} onClick={() => run(() => api('PATCH', `/api/facilities/${f.id}`, { designated: !f.designated }))}>
            {f.designated ? 'Remove from official list' : 'Add to official list'}
          </button>
        </div>
      )}
      {!hosp && (
        <div className="row">
          <input className="input" type="number" min="1" placeholder="correct capacity" value={cap} onChange={(e) => setCap(e.target.value)} />
          <button className="btn sm" disabled={busy || !(cap > 0)} onClick={() => run(() => api('PATCH', `/api/facilities/${f.id}`, { designated: f.designated, capacity: Number(cap) })).then(() => setCap(''))}>Save capacity</button>
        </div>
      )}
    </>
  )
}
