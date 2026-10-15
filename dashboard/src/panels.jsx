// Situation panels: replay clock, cyclone, severity (+ apply suggested severity), rivers, shelters.
import { useState } from 'react'
import { IMD_GRADES, LEVEL_COLORS, api, fmtIST, istToUtcIso } from './api'
import { ErrorLine, Level, Panel, useAction } from './ui'

// Key moments of Cyclone Michaung for the replay (IST).
const MOMENTS = [
  ['2023-12-02T12:00', '2 Dec noon: deep depression far out at sea'],
  ['2023-12-03T17:30', '3 Dec evening: red alert, emergency declared'],
  ['2023-12-04T08:00', '4 Dec morning: storm closest, rain intensifies'],
  ['2023-12-04T17:30', '4 Dec evening: peak severity across the city'],
  ['2023-12-05T12:00', '5 Dec noon: rivers at their peak'],
]
const SPEEDS = [
  [1, 'real time'],
  [60, '1 min = 1 h'],
  [360, '10 s = 1 h'],
  [1800, '2 s = 1 h'],
]

export function ReplayClock({ clock, onChange }) {
  const { busy, error, run } = useAction(onChange)
  const setAt = (local) => run(() => api('POST', '/api/ops/clock', { at: istToUtcIso(local), speed: clock?.speed || 1 }))
  const setSpeed = (speed) => run(() => api('POST', '/api/ops/clock', { at: clock.now, speed }))

  return (
    <Panel title="Replay clock" right={clock?.simulated ? 'REPLAY' : 'LIVE'}>
      <div className="clock">{fmtIST(clock?.now)}</div>
      <div className="row">
        <label>Speed</label>
        {SPEEDS.map(([s, label]) => (
          <button key={s} disabled={busy || !clock} className={clock?.speed === s ? 'on' : ''}
                  title={label} onClick={() => setSpeed(s)}>
            {s}×
          </button>
        ))}
      </div>
      <div className="moments">
        {MOMENTS.map(([local, label]) => (
          <button key={local} disabled={busy} onClick={() => setAt(local)}>{label}</button>
        ))}
      </div>
      <button className="link" disabled={busy} onClick={() => run(() => api('DELETE', '/api/ops/clock'))}>
        back to real time
      </button>
      <ErrorLine error={error} />
    </Panel>
  )
}

export function StormPanel({ storm, onShow }) {
  const s = storm?.latest
  return (
    <Panel title="Cyclone" right={<button className="link" onClick={onShow}>show track</button>}>
      {!s ? (
        <p className="muted">No cyclone on record yet at this time.</p>
      ) : (
        <>
          <div className="big">{storm.storm}</div>
          <div className="storm-grade">{IMD_GRADES[s.grade] || (s.grade ? s.grade : 'Low pressure area')}</div>
          <div className="stats">
            <div><b>{s.wind_kmh ?? '-'}</b><span>km/h wind</span></div>
            <div><b>{s.pressure_hpa ?? '-'}</b><span>hPa</span></div>
            <div><b>{s.dist_to_chennai_km}</b><span>km from Chennai</span></div>
          </div>
          <p className="muted small">Source: IBTrACS ({s.agency === 'newdelhi' ? 'IMD New Delhi' : 'JTWC'}), {fmtIST(s.at)}</p>
        </>
      )}
    </Panel>
  )
}

export function RiversPanel({ rivers }) {
  const list = rivers?.rivers || []
  return (
    <Panel title="Rivers (GloFAS)">
      {list.length === 0 && <p className="muted">No river data loaded.</p>}
      {list.map((r) => {
        const x = r.times_normal ?? 0
        const cls = x >= 10 ? 'danger' : x >= 3 ? 'warn' : ''
        const pct = Math.min(Math.log10(Math.max(x, 1)) / Math.log10(40), 1) * 100
        return (
          <div key={r.id} className="river" title={r.note}>
            <div className="river-head">
              <span>{r.name}</span>
              <b className={cls}>{r.times_normal ?? '-'}× normal</b>
            </div>
            <div className="bar"><div style={{ width: `${pct}%` }} className={cls} /></div>
            <div className="muted small">{r.discharge_m3s ?? '-'} m³/s · normal {r.normal_m3s} m³/s</div>
          </div>
        )
      })}
    </Panel>
  )
}

export function SeverityPanel({ severity, onFocus, refresh }) {
  const zones = [...(severity?.zones || [])].sort((a, b) => b.score - a.score)
  const cells = severity?.cells || []
  const count = (lvl) => cells.filter((c) => c.level === lvl).length
  const { busy, error, run } = useAction(refresh)
  const [msg, setMsg] = useState(null)
  const differs = zones.filter((z) => Math.abs(z.score - z.official_severity) >= 0.01).length
  const apply = () => window.confirm('Write the live suggested severity into every hazard zone? Allocation and rescue scores will use the new values.') &&
    run(async () => {
      const r = await api('POST', '/api/hazards/apply-suggested-severity')
      setMsg(`Updated ${r.zones.length} zone(s): ` + r.zones.map((z) => `${z.name.replace(' (approx.)', '')} ${Math.round(z.old * 100)}→${Math.round(z.new * 100)}%`).join(', '))
    })
  return (
    <Panel title="Area severity">
      <div className="level-counts">
        {['SEVERE', 'HIGH', 'MODERATE', 'LOW'].map((l) => (
          <div key={l} style={{ borderColor: LEVEL_COLORS[l] }}><b>{count(l)}</b><span>{l.toLowerCase()}</span></div>
        ))}
      </div>
      <p className="muted small">Grid cells (≈11 km) from rain, gusts and river flow. Flood zones below (official → live suggested):</p>
      {zones.length > 0 && (
        <button className="primary wide" disabled={busy} onClick={apply}
                title="Officials stay in control: severity is only changed when you press this">
          Apply suggested severity to all zones{differs ? ` (${differs} differ)` : ''}
        </button>
      )}
      {msg && <p className="muted small">{msg}</p>}
      <ErrorLine error={error} />
      {zones.map((z) => (
        <button key={z.hazard_zone_id} className="zone" onClick={() => onFocus({ kind: 'point', lat: z.lat, lon: z.lon })}>
          <span className="zone-name">{z.name || `Zone ${z.hazard_zone_id}`}</span>
          <span className="zone-sev">
            <span className="muted small">{Math.round(z.official_severity * 100)}% → {Math.round(z.score * 100)}%</span>{' '}
            <Level level={z.level} />
          </span>
          <span className="muted small zone-why">{z.reasons[0] || 'no warning signs yet'}</span>
        </button>
      ))}
      {zones.length === 0 && <p className="muted">No active emergency.</p>}
    </Panel>
  )
}

export function SheltersPanel({ shelters, onFocus }) {
  const list = shelters || []
  const open = list.filter((s) => s.status === 'open')
  const cap = open.reduce((a, s) => a + s.capacity, 0)
  const assigned = list.reduce((a, s) => a + s.assigned, 0)
  const inside = list.reduce((a, s) => a + s.checked_in, 0)
  const needs = (k) => list.reduce((a, s) => a + (s.needs?.checked_in?.[k] || 0), 0)
  const short = list.filter((s) => ['food', 'water', 'medical', 'power'].some((k) => ['low', 'out'].includes(s.supplies?.[k])))
  const wet = open.filter((s) => s.hazard >= 0.4)
  return (
    <Panel title="Shelters">
      <div className="stats">
        <div><b>{open.length}/{list.length}</b><span>open</span></div>
        <div><b>{cap.toLocaleString('en-IN')}</b><span>places</span></div>
        <div><b>{assigned.toLocaleString('en-IN')}</b><span>assigned</span></div>
        <div><b>{inside.toLocaleString('en-IN')}</b><span>checked in</span></div>
      </div>
      <p className="small">
        Checked in with special needs: 👴 {needs('elderly')} elderly · ♿ {needs('disabled')} disabled · 🤰 {needs('pregnant')} pregnant
      </p>
      {short.map((s) => (
        <button key={s.id} className="link warn block" onClick={() => onFocus?.({ kind: 'point', lat: s.lat, lon: s.lon })}>
          ⚠ {s.name.replace('DEMO ', '')}: {['food', 'water', 'medical', 'power'].filter((k) => ['low', 'out'].includes(s.supplies?.[k]))
            .map((k) => `${k} ${s.supplies[k]}`).join(', ')}
        </button>
      ))}
      {wet.length > 0 && <p className="small warn">⚠ {wet.length} open shelter(s) inside a HIGH/SEVERE hazard zone: last resort only.</p>}
      <p className="muted small">Click a shelter on the map to open/close it, change its capacity or update its supplies.</p>
    </Panel>
  )
}
