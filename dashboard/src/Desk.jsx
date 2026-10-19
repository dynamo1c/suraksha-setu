// The shelter desk: a phone / tablet page for the shelter manager, opened with the shelter's code
// (no official passcode). Check people in and out, ask them to help, mark jobs done, the requests box,
// supplies and usable capacity. Served at /desk by the same dashboard build.
import { useEffect, useMemo, useState } from 'react'

const STORE = 'suraksha.deskCode'
const SUPPLY = ['food', 'water', 'medical', 'power']
const LEVELS = ['ok', 'low', 'out']

function deskApi(code, method, path, body) {
  return fetch(path, {
    method, headers: { 'X-Shelter-Code': code, ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  }).then(async (r) => {
    const d = await r.json().catch(() => null)
    if (!r.ok) throw new Error(r.status === 401 ? 'Wrong or old shelter code' : d?.detail?.[0]?.msg || d?.detail || `failed (${r.status})`)
    return d
  })
}

export default function Desk() {
  const [code, setCode] = useState(() => { try { return localStorage.getItem(STORE) || '' } catch { return '' } })
  const [typed, setTyped] = useState('')
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  const [tab, setTab] = useState('people')
  const [busy, setBusy] = useState(false)
  const call = (method, path, body) => deskApi(code, method, path, body)
  const load = () => call('GET', '/api/desk').then((x) => { setD(x); setErr(null) }).catch((e) => { setErr(e.message); if (/code/.test(e.message)) setD(null) })
  useEffect(() => { if (code) { load(); const i = setInterval(load, 8000); return () => clearInterval(i) } }, [code]) // eslint-disable-line react-hooks/exhaustive-deps
  const act = (fn) => { setBusy(true); return fn().then(load).catch((e) => setErr(e.message)).finally(() => setBusy(false)) }
  const signIn = () => { const c = typed.trim().toUpperCase(); try { localStorage.setItem(STORE, c) } catch { /* private tab */ } setCode(c) }

  if (!code || (!d && err)) {
    return (
      <div className="desk">
        <h1>Shelter desk</h1>
        <p className="muted">Enter the 6-letter shelter code from the command center.</p>
        <input className="input big" value={typed} maxLength={8} placeholder="e.g. WPRH8A" onChange={(e) => setTyped(e.target.value)} />
        <button className="btn primary big" disabled={typed.trim().length < 4} onClick={signIn}>Open</button>
        {err && <p className="err">{err}</p>}
      </div>
    )
  }
  if (!d) return <div className="desk"><p className="muted">Loading…</p></div>
  return (
    <div className="desk">
      <header>
        <div>
          <h1>{d.name.replace(/^DEMO /, '')}</h1>
          <div className="muted small">{d.emergency}</div>
        </div>
        <button className="btn sm" onClick={() => { try { localStorage.removeItem(STORE) } catch { /* ignore */ } setCode(''); setD(null) }}>Sign out</button>
      </header>
      <div className="desk-kpis">
        <div><b>{d.occupants}</b><span>inside / {d.capacity}</span></div>
        <div><b>{d.staffed_pct}%</b><span>staffed</span></div>
        <div><b>{d.gaps}</b><span>open jobs</span></div>
        <div><b>{d.requests.filter((r) => r.status === 'open').length}</b><span>requests</span></div>
      </div>
      <nav className="desk-tabs">
        {[['people', 'People'], ['jobs', 'Jobs'], ['requests', 'Requests'], ['supplies', 'Supplies']].map(([k, l]) => (
          <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}</button>))}
      </nav>
      {err && <p className="err">{err}</p>}
      {tab === 'people' && <People d={d} busy={busy} act={act} call={call} />}
      {tab === 'jobs' && <Jobs d={d} busy={busy} act={act} call={call} />}
      {tab === 'requests' && <Requests d={d} busy={busy} act={act} call={call} />}
      {tab === 'supplies' && <Supplies d={d} busy={busy} act={act} call={call} />}
    </div>
  )
}

function People({ d, busy, act, call }) {
  const [q, setQ] = useState('')
  const [phone, setPhone] = useState('')
  const [fam, setFam] = useState('')
  const needle = q.trim().toLowerCase()
  const list = useMemo(() => d.people.filter((p) => !needle || (p.name || '').toLowerCase().includes(needle) || (p.phone || '').includes(needle)
    || (p.family || '').toLowerCase().includes(needle)), [d.people, needle])
  return (
    <>
      <div className="desk-card">
        <b>Check someone in</b>
        <div className="row">
          <input className="input" value={phone} inputMode="numeric" maxLength={10} placeholder="Mobile number" onChange={(e) => setPhone(e.target.value)} />
          <button className="btn primary" disabled={busy || phone.length !== 10} onClick={() => act(() => call('POST', '/api/desk/checkin', { phone }).then(() => setPhone('')))}>Check in</button>
        </div>
        <div className="row">
          <input className="input" value={fam} maxLength={12} placeholder="or family code (whole family)" onChange={(e) => setFam(e.target.value)} />
          <button className="btn" disabled={busy || fam.trim().length < 4} onClick={() => act(() => call('POST', '/api/desk/checkin', { family_code: fam }).then(() => setFam('')))}>Family in</button>
        </div>
      </div>
      <input className="input" value={q} placeholder={`Search ${d.people.length} people: name, phone, family code`} onChange={(e) => setQ(e.target.value)} />
      {list.map((p) => (
        <div key={p.id} className="desk-card">
          <div className="row" style={{ justifyContent: 'space-between' }}>
            <b>{p.name}</b><span className="muted small">{p.age ? `${p.age} yrs` : ''}{p.family ? ` · family ${p.family}` : ''}</span>
          </div>
          {(p.needs.elderly + p.needs.disabled + p.needs.pregnant > 0 || p.medical_notes) && (
            <div className="small">{p.needs.elderly ? 'elderly · ' : ''}{p.needs.disabled ? 'disabled · ' : ''}{p.needs.pregnant ? 'pregnant · ' : ''}{p.medical_notes || ''}</div>
          )}
          {p.skills.length > 0 && (
            <div className="tags">{p.skills.map((s) => (
              <span key={s.skill} className={`tag ${s.verified ? 'green' : ''}`}>{s.label}{s.verified ? ' ✓' : ''}
                {!s.verified && ['doctor', 'nurse', 'pharmacist'].includes(s.skill) && (
                  <button className="link" disabled={busy} onClick={() => act(() => call('POST', '/api/desk/verify', { citizen_id: p.id, skill: s.skill }))}> · ID checked</button>)}
              </span>))}</div>
          )}
          <div className="row small" style={{ justifyContent: 'space-between' }}>
            <span>{p.role ? <>Job: <b>{d.role_list.find((r) => r.key === p.role.role)?.label}</b> ({p.role.status})</> : p.volunteer ? 'Willing to volunteer' : ''}</span>
            <button className="btn sm" disabled={busy} onClick={() => act(() => call('POST', '/api/desk/checkout', { citizen_id: p.id }))}>Left the shelter</button>
          </div>
        </div>
      ))}
    </>
  )
}

function Jobs({ d, busy, act, call }) {
  return (
    <>
      {d.gaps > 0 && d.roles.some((r) => r.gap > 0 && r.candidates.length) && <button className="btn primary big" disabled={busy} onClick={() => act(() => call('POST', '/api/desk/fill'))}>Ask people for all {d.gaps} open places</button>}
      {d.roles.map((r) => (
        <div key={r.key} className="desk-card">
          <div className="row" style={{ justifyContent: 'space-between' }}><b>{r.label}</b><span className="num">{r.filled}/{r.needed}</span></div>
          {d.assignments.filter((a) => a.role === r.key).map((a) => (
            <div key={a.id} className="row small" style={{ justifyContent: 'space-between' }}>
              <span>{a.name} · {a.status}</span>
              <span className="row" style={{ gap: 4 }}>
                {a.status === 'asked' && <button className="btn sm" disabled={busy} onClick={() => act(() => call('POST', `/api/desk/assignments/${a.id}`, { status: 'accepted' }))}>Said yes</button>}
                {a.status === 'asked' && <button className="btn sm" disabled={busy} onClick={() => act(() => call('POST', `/api/desk/assignments/${a.id}`, { status: 'declined' }))}>Said no</button>}
                {a.status === 'accepted' && <button className="btn sm" disabled={busy} onClick={() => act(() => call('POST', `/api/desk/assignments/${a.id}`, { status: 'done' }))}>Shift done</button>}
              </span>
            </div>
          ))}
          {r.gap > 0 && r.candidates.slice(0, 3).map((c) => (
            <div key={c.id} className="row small" style={{ justifyContent: 'space-between' }}>
              <span>{c.name} <span className="muted">· {c.why}</span></span>
              <button className="btn sm" disabled={busy} onClick={() => act(() => call('POST', '/api/desk/ask', { citizen_id: c.id, role: r.key }))}>Ask</button>
            </div>
          ))}
          {r.gap > 0 && !r.candidates.length && <div className="small err">Nobody inside fits: ask the command center.</div>}
        </div>
      ))}
    </>
  )
}

function Requests({ d, busy, act, call }) {
  if (!d.requests.length) return <p className="muted">No requests. People send them from the app ("baby food", "medicine", "toilets blocked").</p>
  return d.requests.map((r) => (
    <div key={r.id} className={`desk-card ${r.status === 'done' ? 'done' : ''}`}>
      <div className="row" style={{ justifyContent: 'space-between' }}><b>{r.kind}</b><span className="muted small">{new Date(r.at).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}</span></div>
      <div>{r.text}</div>
      {r.status === 'open' && <button className="btn sm" disabled={busy} onClick={() => act(() => call('POST', `/api/desk/requests/${r.id}/done`))}>Done</button>}
    </div>
  ))
}

function Supplies({ d, busy, act, call }) {
  const [cap, setCap] = useState('')
  const s = d.supplies || {}
  return (
    <>
      {SUPPLY.map((k) => (
        <div key={k} className="desk-card row" style={{ justifyContent: 'space-between' }}>
          <b style={{ textTransform: 'capitalize' }}>{k}</b>
          <span className="row" style={{ gap: 4 }}>
            {LEVELS.map((l) => (
              <button key={l} className={`btn sm ${s[k] === l ? (l === 'ok' ? 'green-soft' : 'danger-soft') : ''}`} disabled={busy}
                      onClick={() => act(() => call('PATCH', '/api/desk/shelter', { supplies: { [k]: l } }))}>{l}</button>))}
          </span>
        </div>
      ))}
      <div className="desk-card">
        <b>Usable places</b> <span className="muted small">(now {d.capacity}; lower it if rooms are lost)</span>
        <div className="row">
          <input className="input" type="number" min="0" value={cap} placeholder={String(d.capacity)} onChange={(e) => setCap(e.target.value)} />
          <button className="btn" disabled={busy || cap === ''} onClick={() => act(() => call('PATCH', '/api/desk/shelter', { capacity: Number(cap) }).then(() => setCap('')))}>Save</button>
        </div>
      </div>
    </>
  )
}
