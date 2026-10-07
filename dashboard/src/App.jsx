// Suraksha Setu command dashboard: map on the right, situation panels on the left.
import { useState } from 'react'
import MapView from './MapView'
import { IMD_GRADES, LEVEL_COLORS, api, fmtIST, istToUtcIso, useLiveData } from './api'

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

function Panel({ title, children, right }) {
  return (
    <section className="panel">
      <h2>
        {title}
        {right && <span className="panel-right">{right}</span>}
      </h2>
      {children}
    </section>
  )
}

function Level({ level }) {
  return <span className="level" style={{ background: LEVEL_COLORS[level] || '#999' }}>{level}</span>
}

function ReplayClock({ clock, onChange }) {
  const [busy, setBusy] = useState(false)
  const run = async (fn) => {
    setBusy(true)
    try {
      await fn()
      onChange()
    } finally {
      setBusy(false)
    }
  }
  const setAt = (local, speed = clock?.speed || 1) =>
    run(() => api('POST', '/api/ops/clock', { at: istToUtcIso(local), speed }))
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
    </Panel>
  )
}

function StormPanel({ storm, onShow }) {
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

function RiversPanel({ rivers }) {
  const list = rivers?.rivers || []
  return (
    <Panel title="Rivers (GloFAS)">
      {list.length === 0 && <p className="muted">No river data loaded.</p>}
      {list.map((r) => {
        const x = r.times_normal ?? 0
        const pct = Math.min(Math.log10(Math.max(x, 1)) / Math.log10(40), 1) * 100
        return (
          <div key={r.id} className="river" title={r.note}>
            <div className="river-head">
              <span>{r.name}</span>
              <b className={x >= 10 ? 'danger' : x >= 3 ? 'warn' : ''}>{r.times_normal ?? '-'}× normal</b>
            </div>
            <div className="bar"><div style={{ width: `${pct}%` }} className={x >= 10 ? 'danger' : x >= 3 ? 'warn' : ''} /></div>
            <div className="muted small">{r.discharge_m3s ?? '-'} m³/s · normal {r.normal_m3s} m³/s</div>
          </div>
        )
      })}
    </Panel>
  )
}

function SeverityPanel({ severity, onFocus }) {
  const zones = [...(severity?.zones || [])].sort((a, b) => b.score - a.score)
  const cells = severity?.cells || []
  const count = (lvl) => cells.filter((c) => c.level === lvl).length
  return (
    <Panel title="Area severity">
      <div className="level-counts">
        {['SEVERE', 'HIGH', 'MODERATE', 'LOW'].map((l) => (
          <div key={l} style={{ borderColor: LEVEL_COLORS[l] }}><b>{count(l)}</b><span>{l.toLowerCase()}</span></div>
        ))}
      </div>
      <p className="muted small">Grid cells (≈11 km) from rain, gusts and river flow. Flood zones below:</p>
      {zones.map((z) => (
        <button key={z.hazard_zone_id} className="zone" onClick={() => onFocus({ kind: 'point', lat: z.lat, lon: z.lon })}>
          <span className="zone-name">{z.name || `Zone ${z.hazard_zone_id}`}</span>
          <Level level={z.level} />
          <span className="muted small zone-why">{z.reasons[0] || 'no warning signs yet'}</span>
        </button>
      ))}
      {zones.length === 0 && <p className="muted">No active emergency.</p>}
    </Panel>
  )
}

function SheltersPanel({ shelters }) {
  const list = shelters || []
  const open = list.filter((s) => s.status === 'open')
  const cap = open.reduce((a, s) => a + s.capacity, 0)
  const assigned = list.reduce((a, s) => a + s.assigned, 0)
  const inside = list.reduce((a, s) => a + s.checked_in, 0)
  return (
    <Panel title="Shelters">
      <div className="stats">
        <div><b>{open.length}/{list.length}</b><span>open</span></div>
        <div><b>{cap.toLocaleString('en-IN')}</b><span>places</span></div>
        <div><b>{assigned.toLocaleString('en-IN')}</b><span>assigned</span></div>
        <div><b>{inside.toLocaleString('en-IN')}</b><span>checked in</span></div>
      </div>
    </Panel>
  )
}

export default function App() {
  const { data, error, connected, refresh } = useLiveData(5000)
  const [focus, setFocus] = useState(null)
  const em = data.emergency

  return (
    <div className="app">
      <aside className="sidebar">
        <header>
          <h1>Suraksha Setu</h1>
          <div className="subtitle">Command dashboard</div>
          <div className={`status ${em ? 'emergency' : ''}`}>
            {em ? `EMERGENCY: ${em.name}` : 'No emergency declared'}
          </div>
          <div className="muted small">
            {error ? <span className="danger">{error}</span> : connected ? '● live updates on' : '○ reconnecting…'}
          </div>
        </header>
        <ReplayClock clock={data.clock} onChange={refresh} />
        <StormPanel storm={data.storm} onShow={() => setFocus({ kind: 'storm', t: Date.now() })} />
        <SeverityPanel severity={data.severity} onFocus={(f) => setFocus({ ...f, t: Date.now() })} />
        <RiversPanel rivers={data.rivers} />
        <SheltersPanel shelters={data.shelters} />
        <p className="muted small footnote">
          DEMO data: shelters and flood zones are approximate. Weather: Open-Meteo (ECMWF IFS). Rivers: GloFAS. Track: IBTrACS.
        </p>
      </aside>
      <main>
        <MapView data={data} focus={focus} />
        <button className="map-btn" onClick={() => setFocus({ kind: 'city', t: Date.now() })}>Chennai</button>
      </main>
    </div>
  )
}
