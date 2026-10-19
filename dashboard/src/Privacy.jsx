// What location data is stored and when it is deleted (services/privacy.py). Officials can delete an
// ended emergency's locations early; the timer does it by itself after the retention time.
import { useEffect, useState } from 'react'
import { api, fmtIST } from './api'
import { Badge, ConfirmButton, ErrorLine, Icon, Section, useAction } from './ui'

const day = (iso) => (iso ? fmtIST(iso).split(',')[0] : '-')

export function PrivacyPanel() {
  const [p, setP] = useState(null)
  const load = () => api('GET', '/api/ops/privacy').then(setP).catch(() => {})
  const { busy, error, run } = useAction(load)
  useEffect(() => { load(); const i = setInterval(load, 30000); return () => clearInterval(i) }, [])
  if (!p) return null
  return (
    <Section title="Privacy: location data" right={<Badge tone="green"><Icon name="shield" size={11} /> deleted after {p.retention_days} days</Badge>}>
      <ul className="privacy-rules">{p.rules.map((r) => <li key={r}>{r}</li>)}</ul>
      {p.emergencies.map((e) => (
        <div key={e.id} className="card">
          <div className="row" style={{ justifyContent: 'space-between' }}>
            <b className="small">{e.name.replace(' (DEMO replay)', '')}</b>
            {e.active ? <Badge tone="red">active</Badge> : e.purged_at ? <Badge tone="green">deleted</Badge> : !e.real ? <Badge tone="neutral">replay</Badge> : <Badge tone="amber">ended</Badge>}
          </div>
          <div className="small muted">
            {e.purged_at
              ? <>Locations deleted on {day(e.purged_at)}; {e.anonymous_cells} anonymous area counts kept.</>
              : <>{e.fixes.toLocaleString('en-IN')} {e.fixes === 1 ? 'location' : 'locations'} from {e.people} {e.people === 1 ? 'person' : 'people'}
                {e.first_fix ? `, ${day(e.first_fix)} to ${day(e.last_fix)}` : ''} · {e.zone_stays} hazard-zone stays · {e.routes} routes</>}
          </div>
          {!e.purged_at && (
            <div className="small" style={{ marginTop: 3 }}>
              {!e.real ? <>Simulated people only (archive replay): kept for the demo.</>
                : e.active ? <>Kept while the emergency is on (rescue teams need them). Deleted {p.retention_days} days after it ends.</>
                  : <>Deleted automatically on <b>{day(e.purge_at)}</b>.</>}
            </div>
          )}
          {!e.active && e.real && !e.purged_at && e.fixes > 0 && (
            <ConfirmButton className="btn sm danger-soft" disabled={busy} confirmLabel="Confirm: delete now"
                           onConfirm={() => run(() => api('POST', `/api/ops/privacy/${e.id}/purge`))}>Delete these locations now</ConfirmButton>
          )}
        </div>
      ))}
      <ErrorLine error={error} />
    </Section>
  )
}
