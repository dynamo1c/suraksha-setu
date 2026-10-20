// Situation report (/report): one printable page for the district collector. "Save as PDF" is the
// browser's print dialog; CSV tables download with the official passcode in a header (not the URL).
import { useEffect, useState } from 'react'
import { api, fmtIST, getKey } from './api'

const BUCKET = [['in_shelter', 'In a shelter'], ['safe_elsewhere', 'Safe elsewhere'], ['needs_rescue', 'Needs rescue'],
  ['watch', 'Watch'], ['unaccounted', 'Not accounted for']]

async function download(section) {
  const r = await fetch(`/api/ops/sitrep.csv?section=${section}`, { headers: { 'X-Official-Key': getKey() } })
  const blob = await r.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `sitrep-${section}.csv`
  a.click()
  URL.revokeObjectURL(a.href)
}

export default function Report() {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => { api('GET', '/api/ops/sitrep').then(setD).catch((e) => setErr(e.message)) }, [])
  if (err) return <div className="report"><h1>Situation report</h1><p>{err}. Open the dashboard and unlock with the official passcode first.</p></div>
  if (!d) return <div className="report"><p>Building the report…</p></div>
  const t = d.totals
  return (
    <div className="report">
      <header>
        <div>
          <h1>Situation report</h1>
          <div><b>{d.emergency.name}</b> · declared {fmtIST(d.emergency.declared_at)}</div>
          <div className="muted">As at {fmtIST(d.as_at)}{d.mode === 'replay' ? ' (replay of a past disaster, simulated people)' : ''}</div>
        </div>
        <div className="no-print">
          <button onClick={() => window.print()}>Print / Save as PDF</button>
          <button onClick={() => download('areas')}>Areas CSV</button>
          <button onClick={() => download('shelters')}>Shelters CSV</button>
          <button onClick={() => download('unaccounted')}>Unaccounted CSV</button>
        </div>
      </header>

      <h2>People</h2>
      <div className="rep-kpis">
        <div><b>{t.people}</b><span>in the area (registered or heard)</span></div>
        <div><b>{t.households}</b><span>households</span></div>
        {BUCKET.map(([k, l]) => <div key={k} className={k}><b>{t[k] || 0}</b><span>{l}</span></div>)}
      </div>
      {t.outside_area > 0 && <p className="muted">{t.outside_area} other registered people live outside the declared area and have not reported from it: not counted here.</p>}
      {d.split_households > 0 && <p>{d.split_households} household(s) are split: some members safe, others not.</p>}

      <h2>By area (PIN code)</h2>
      <table><thead><tr><th>Area</th><th>Total</th><th>Shelter</th><th>Safe</th><th>Rescue</th><th>Watch</th><th>Not accounted</th></tr></thead>
        <tbody>{d.by_area.map((a) => <tr key={a.area}><td>{a.area}</td><td>{a.total}</td><td>{a.in_shelter}</td><td>{a.safe_elsewhere}</td>
          <td className={a.needs_rescue ? 'bad' : ''}>{a.needs_rescue}</td><td>{a.watch}</td><td className={a.unaccounted ? 'bad' : ''}>{a.unaccounted}</td></tr>)}</tbody></table>

      <h2>Shelters ({d.shelters.filter((s) => s.inside).length} in use · {d.shelter_totals.inside} of {d.shelter_totals.capacity.toLocaleString('en-IN')} places)</h2>
      <p className="muted">Inside: {d.shelter_totals.children} children · {d.shelter_totals.elderly} elderly · {d.shelter_totals.disabled} disabled · {d.shelter_totals.pregnant} pregnant (for supplies and care).</p>
      <table><thead><tr><th>Shelter</th><th>Inside / places</th><th>Children</th><th>Elderly</th><th>Disabled</th><th>Pregnant</th><th>Supplies</th><th>Staffed</th><th>Requests</th></tr></thead>
        <tbody>{d.shelters.filter((s) => s.inside || s.open_requests).map((s) => (
          <tr key={s.id}><td>{s.name}</td><td>{s.inside} / {s.capacity}</td><td>{s.children}</td><td>{s.elderly}</td><td>{s.disabled}</td><td>{s.pregnant}</td>
            <td>{Object.entries(s.supplies).map(([k, v]) => <span key={k} className={v === 'ok' ? '' : 'bad'}>{k} {v} </span>)}</td>
            <td>{s.staffed_pct === null ? '-' : `${s.staffed_pct}%`}</td><td>{s.open_requests || ''}</td></tr>))}</tbody></table>

      <h2>Rescue</h2>
      <p>{d.rescue.open} waiting for a team · {d.rescue.active} active · {d.rescue.closed} rescued · {d.rescue.dismissed} dismissed · {d.rescue.cancelled} cancelled
        {d.rescue.oldest_wait_min !== null ? ` · oldest wait ${d.rescue.oldest_wait_min} min` : ''}
        {d.rescue.median_to_team_min !== null ? ` · median ${d.rescue.median_to_team_min} min to a team` : ''}
        {d.rescue.median_to_rescue_min !== null ? ` · median ${d.rescue.median_to_rescue_min} min to rescued` : ''}</p>

      {d.evacuation.length > 0 && (<>
        <h2>Evacuation orders</h2>
        <table><thead><tr><th>Zone</th><th>Order</th><th>Issued</th><th>Households</th><th>Sheltered</th><th>Safe</th><th>Moving</th><th>Late</th></tr></thead>
          <tbody>{d.evacuation.map((o, i) => <tr key={i}><td>{o.zone}</td><td>{o.level} ({o.status})</td><td>{fmtIST(o.issued_at)}</td><td>{o.households}</td>
            <td>{o.sheltered}</td><td>{o.safe}</td><td>{o.moving}</td><td className={o.late ? 'bad' : ''}>{o.late}</td></tr>)}</tbody></table>
      </>)}

      <h2>Roads and messages</h2>
      <p>{d.roads.blocked_or_flooded} roads blocked or flooded · {d.roads.households_rerouted} household route changes ·
        SMS: {d.sms.inbound} received, {Object.entries(d.sms.outbound).map(([k, v]) => `${v} ${k}`).join(', ') || 'none sent'} · {d.broadcasts} broadcasts</p>

      <h2>Search list: needs rescue, watch or not accounted for ({d.unaccounted.length})</h2>
      <p className="muted">Highest score first, with the last known place and time. Personal data: for officials only.</p>
      <table><thead><tr><th>Name</th><th>Phone</th><th>PIN</th><th>Status</th><th>Last seen</th><th>Last place</th><th>Why</th></tr></thead>
        <tbody>{d.unaccounted.slice(0, 200).map((u) => <tr key={u.id}><td>{u.name}</td><td>{u.phone}</td><td>{u.pincode || ''}</td><td>{u.status}</td>
          <td>{u.last_seen ? fmtIST(u.last_seen) : 'never'}</td><td>{u.lat !== null ? `${u.lat}, ${u.lon}` : ''}</td><td>{u.reasons}</td></tr>)}</tbody></table>
      {d.unaccounted.length > 200 && <p className="muted">+{d.unaccounted.length - 200} more in the CSV.</p>}
      <footer className="muted">Suraksha Setu · generated {fmtIST(d.as_at)}</footer>
    </div>
  )
}
