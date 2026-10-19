// Shelter operations (services/shelter_ops.py): the jobs a shelter needs for its crowd, who could do
// them (skills people offered at sign-up), asking them, and the shelter desk code.
import { useEffect, useState } from 'react'
import { api } from './api'
import { Badge, ConfirmButton, ErrorLine, Icon, Section, useAction } from './ui'

/** Inspector: one shelter's staffing (official view of the desk page). */
export function StaffingBox({ shelterId }) {
  const [d, setD] = useState(null)
  const load = () => api('GET', `/api/desk?shelter_id=${shelterId}`).then(setD).catch((e) => setD({ error: e.message }))
  const { busy, error, run } = useAction(load)
  useEffect(() => { load(); const i = setInterval(load, 10000); return () => clearInterval(i) }, [shelterId]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return null
  if (d.error) return <p className="muted small" style={{ margin: 0 }}>Staffing: {d.error}</p>
  const ask = (citizen_id, role) => run(() => api('POST', `/api/desk/ask?shelter_id=${shelterId}`, { citizen_id, role }))
  return (
    <div className="staffing">
      <div className="insp-kind">SHELTER WORKFORCE · FROM THE PEOPLE INSIDE</div>
      <div className="row small" style={{ justifyContent: 'space-between' }}>
        <span><b>{d.occupants}</b> inside · {d.children} children · {d.elderly} elderly / disabled</span>
        <Badge tone={d.staffed_pct >= 100 ? 'green' : d.staffed_pct >= 50 ? 'amber' : 'red'}>staffed {d.staffed_pct}%</Badge>
      </div>
      {d.roles.length === 0 && <p className="muted small" style={{ margin: 0 }}>Nobody inside yet: no jobs needed.</p>}
      {d.roles.map((r) => (
        <div key={r.key} className="role-row">
          <div className="row small" style={{ justifyContent: 'space-between' }}>
            <span><b>{r.label}</b></span>
            <span className="num">{r.filled}/{r.needed}{r.asked ? ` · ${r.asked} asked` : ''}</span>
          </div>
          {r.gap > 0 && (
            r.candidates.length ? (
              <div className="row" style={{ flexWrap: 'wrap', gap: 4 }}>
                {r.candidates.slice(0, 3).map((c) => (
                  <button key={c.id} className="chip" disabled={busy} title={c.why} onClick={() => ask(c.id, r.key)}>
                    Ask {c.name} <span className="muted">· {c.why}</span></button>
                ))}
              </div>
            ) : <div className="small" style={{ color: 'var(--red)' }}>Nobody inside fits: request help from outside / another shelter.</div>
          )}
        </div>
      ))}
      <div className="row" style={{ flexWrap: 'wrap' }}>
        {d.gaps > 0 && <button className="btn sm primary" disabled={busy} onClick={() => run(() => api('POST', `/api/desk/fill?shelter_id=${shelterId}`))}>
          <Icon name="users" size={13} /> Ask volunteers for all {d.gaps} places</button>}
        {d.desk_code
          ? <span className="small">Desk code <b className="mono">{d.desk_code}</b> · page <span className="mono">/desk</span></span>
          : null}
        <ConfirmButton className="btn sm" disabled={busy} confirmLabel={d.desk_code ? 'Confirm: new code (old stops)' : 'Confirm'}
                       onConfirm={() => run(() => api('POST', `/api/shelters/${shelterId}/desk-code`))}>
          <Icon name="lock" size={13} /> {d.desk_code ? 'New desk code' : 'Make desk code'}</ConfirmButton>
      </div>
      {d.open_requests > 0 && <div className="small"><Icon name="message" size={12} /> {d.open_requests} open request(s) in the requests box</div>}
      <ErrorLine error={error} />
    </div>
  )
}

/** Shelters tab: staffing across shelters, doctor moves, and the skills people registered. */
export function ShelterOpsCard({ onPick }) {
  const [d, setD] = useState(null)
  useEffect(() => {
    const load = () => api('GET', '/api/ops/shelter-ops').then(setD).catch(() => {})
    load(); const i = setInterval(load, 15000); return () => clearInterval(i)
  }, [])
  if (!d || !d.shelters) return null
  const rescueSkills = d.skills_registered.filter((s) => s.rescue)
  return (
    <Section title={`Shelter workforce (${d.shelters.length} shelters with people)`}>
      {d.shelters.slice(0, 6).map((s) => (
        <div key={s.shelter_id} className="row small" style={{ justifyContent: 'space-between', cursor: 'pointer' }} onClick={() => onPick(s.shelter_id)}>
          <span className="grow">{s.name.replace(/^DEMO /, '')}</span>
          <span className="muted">{s.occupants} inside</span>
          <Badge tone={s.staffed_pct >= 100 ? 'green' : s.staffed_pct >= 50 ? 'amber' : 'red'}>{s.staffed_pct}%</Badge>
          {s.gaps > 0 && <span className="muted">{s.gaps} open</span>}
          {s.open_requests > 0 && <Badge tone="amber">{s.open_requests} requests</Badge>}
        </div>
      ))}
      {d.transfers.length > 0 && (
        <div className="route-line"><b>Medical moves:</b> {d.transfers.map((t) => `${t.people} from ${t.from_name.replace(/^DEMO /, '')} to ${t.to_name.replace(/^DEMO /, '')}`).join(' · ')}</div>
      )}
      {d.skills_registered.length > 0 && (
        <div className="tags">{d.skills_registered.slice(0, 10).map((s) => <span key={s.skill} className={`tag ${s.rescue ? 'blue' : ''}`}>{s.label}: {s.people}</span>)}</div>
      )}
      {rescueSkills.length > 0 && <p className="small muted" style={{ margin: 0 }}>Boat owners, fishers and swimmers can be called as civilian rescue volunteers.</p>}
    </Section>
  )
}
