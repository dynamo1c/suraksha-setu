// Evacuate before the flood (services/evacuation.py): the forecast per hazard zone for the next 24 h,
// orders officials issue (WARNING = prepare to leave, EVACUATE = leave now), and how each order is going.
// Households with elderly, disabled or pregnant members are told first and get an extra hour.
import { useEffect, useState } from 'react'
import { api, timeIST } from './api'
import { Badge, ConfirmButton, Empty, ErrorLine, Icon, Section, useAction } from './ui'
import { LockNote } from './ops'

const LEVEL = { EVACUATE: ['EVACUATE', 'red'], WARNING: ['WARNING', 'amber'], WATCH: ['WATCH', 'blue'], NONE: ['No action', 'green'] }

function inTime(iso, now) {
  if (!iso) return null
  const m = Math.round((new Date(iso) - new Date(now)) / 60000)
  if (m <= 5) return 'now'
  return m < 60 ? `in ${m} min (${timeIST(iso)})` : `in ${Math.round(m / 60)} h (${timeIST(iso)})`
}

/** 24-hour forecast severity, with the HIGH (0.4) and SEVERE (0.6) lines. */
function Curve({ curve }) {
  if (!curve?.length) return null
  const w = 220, h = 40
  const pts = curve.map(([, s], i) => [(i / (curve.length - 1 || 1)) * w, h - Math.min(1, s) * h])
  const y = (v) => h - v * h
  return (
    <svg width={w} height={h} className="evac-curve" aria-label="forecast severity, next 24 hours">
      <line x1="0" x2={w} y1={y(0.6)} y2={y(0.6)} className="sev" />
      <line x1="0" x2={w} y1={y(0.4)} y2={y(0.4)} className="high" />
      <polyline points={pts.map((p) => p.join(',')).join(' ')} />
    </svg>
  )
}

function Progress({ p }) {
  const seg = [['sheltered', 'green'], ['safe', 'teal'], ['moving', 'blue'], ['waiting', 'muted'], ['not_told', 'line'], ['late', 'red']]
  return (
    <div>
      <div className="evac-bar">
        {seg.map(([k, tone]) => p[k] > 0 && <span key={k} className={tone} style={{ flex: p[k] }} title={`${k.replace('_', ' ')}: ${p[k]}`} />)}
      </div>
      <div className="small muted">{p.sheltered} sheltered · {p.safe} safe · {p.moving} moving · {p.waiting} not yet{p.not_told ? ` · ${p.not_told} wave 2` : ''}
        {p.late ? <b style={{ color: 'var(--red)' }}> · {p.late} late</b> : ''} (of {p.total} households)</div>
    </div>
  )
}

export function EvacuationTab({ emergency, locked, refresh, onSelect }) {
  const [d, setD] = useState(null)
  const load = () => api('GET', '/api/ops/evacuation').then(setD).catch(() => {})
  const { busy, error, run } = useAction(() => { load(); refresh?.() })
  useEffect(() => { if (!locked) { load(); const i = setInterval(load, 15000); return () => clearInterval(i) } }, [locked, emergency?.id])
  if (locked) return <LockNote what="evacuation orders" />
  if (!emergency) return <Empty>No active emergency. Declare one to plan evacuations.</Empty>
  if (!d) return <p className="muted small">Reading the forecast…</p>
  const orders = d.orders || []
  const activeFor = (zid) => orders.find((o) => o.status === 'active' && o.zone_id === zid)
  return (
    <>
      <p className="muted small" style={{ margin: 0 }}>
        Forecast for the next 24 h ({d.mode === 'replay' ? 'replay: the archive\'s next hours' : 'Open-Meteo hourly + river forecast'}).
        Orders go out only when you press a button. Households with elderly, disabled or pregnant members are told first.
      </p>
      <Section title={`Areas (${d.zones.length})`}>
        {d.zones.map((z) => {
          const [label, tone] = LEVEL[z.level] || [z.level, 'neutral']
          const o = activeFor(z.id)
          const when = inTime(z.impact_at, d.now)
          return (
            <div key={z.id} className={`card evac-card ${z.level.toLowerCase()}`}>
              <div className="row" style={{ justifyContent: 'space-between' }}>
                <b className="grow" style={{ cursor: z.id ? 'pointer' : 'default' }} onClick={() => z.id && onSelect({ layer: 'hazards', id: z.id })}>{z.name}</b>
                <Badge tone={tone}>{label}</Badge>
              </div>
              <div className="row" style={{ gap: 10, alignItems: 'center' }}>
                <Curve curve={z.curve} />
                <div className="small">
                  {when ? <>Dangerous <b>{when}</b></> : z.high_at ? <>High risk {inTime(z.high_at, d.now)}</> : <>No danger forecast</>}
                  <div className="muted">peak {Math.round(z.peak * 100)}%</div>
                </div>
              </div>
              {z.reasons.length > 0 && <div className="tags">{z.reasons.slice(0, 4).map((r) => <span key={r} className="tag">{r}</span>)}</div>}
              <div className="small">
                <Icon name="users" size={12} /> {z.households} households · {z.people} people
                {z.vulnerable_households ? <> · <b>{z.vulnerable_households}</b> with elderly / disabled / pregnant (told first)</> : ''}
                {z.sms_households ? <> · {z.sms_households} by SMS</> : ''}
                {z.earliest_leave_by && !o && <> · first leave-by <b>{inTime(z.earliest_leave_by, d.now) === 'now' ? 'now' : timeIST(z.earliest_leave_by)}</b></>}
              </div>
              {o ? (
                <div className="evac-order">
                  <div className="row small" style={{ justifyContent: 'space-between' }}>
                    <span><Badge tone={o.level === 'EVACUATE' ? 'red' : 'amber'}>{o.level} order</Badge> issued {timeIST(o.issued_at)}</span>
                    <span className="num">{o.progress.moving_pct}% moving or safe</span>
                  </div>
                  <Progress p={o.progress} />
                  <div className="row" style={{ flexWrap: 'wrap' }}>
                    {o.level === 'WARNING' && (
                      <ConfirmButton className="btn sm danger-soft" disabled={busy} confirmLabel={`Confirm: EVACUATE ${o.households} households`}
                                     onConfirm={() => run(() => api('POST', '/api/ops/evacuation/orders', { zone_id: z.id, level: 'EVACUATE' }))}>Upgrade to EVACUATE</ConfirmButton>
                    )}
                    {o.progress.late > 0 && (
                      <button className="btn sm primary" disabled={busy} onClick={() => run(() => api('POST', `/api/ops/evacuation/orders/${o.id}/follow-up`))}>
                        <Icon name="flag" size={13} /> Check tasks for {o.progress.late} late household{o.progress.late > 1 ? 's' : ''}</button>
                    )}
                    <ConfirmButton className="btn sm" disabled={busy} confirmLabel="Confirm cancel"
                                   onConfirm={() => run(() => api('POST', `/api/ops/evacuation/orders/${o.id}/cancel`))}>Cancel order</ConfirmButton>
                  </div>
                </div>
              ) : z.households > 0 && (
                <div className="row" style={{ flexWrap: 'wrap' }}>
                  <ConfirmButton className="btn sm" disabled={busy} confirmLabel={`Confirm: warn ${z.households} households`}
                                 onConfirm={() => run(() => api('POST', '/api/ops/evacuation/orders', { zone_id: z.id, level: 'WARNING' }))}>
                    Issue WARNING (prepare to leave)</ConfirmButton>
                  <ConfirmButton className={`btn sm ${z.level === 'EVACUATE' ? 'danger' : 'danger-soft'}`} disabled={busy}
                                 confirmLabel={`Confirm: EVACUATE ${z.households} households`}
                                 onConfirm={() => run(() => api('POST', '/api/ops/evacuation/orders', { zone_id: z.id, level: 'EVACUATE' }))}>
                    Issue EVACUATE</ConfirmButton>
                </div>
              )}
            </div>
          )
        })}
      </Section>
      {orders.filter((o) => o.status !== 'active').length > 0 && (
        <Section title="Earlier orders">
          {orders.filter((o) => o.status !== 'active').map((o) => (
            <div key={o.id} className="row small" style={{ justifyContent: 'space-between' }}>
              <span>{o.level} · {o.zone} · {timeIST(o.issued_at)}</span><Badge tone="neutral">{o.status}</Badge>
            </div>
          ))}
        </Section>
      )}
      <ErrorLine error={error} />
    </>
  )
}
