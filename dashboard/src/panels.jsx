// Right-dock "Hazards & Intel" tab: flood zones (+ apply suggested severity), area severity,
// Cyclone Michaung telemetry and river gauges.
import { useState } from 'react'
import { IMD_GRADES, LEVEL_COLORS, api, fmtIST } from './api'
import { Badge, Bar, Empty, ErrorLine, Icon, Level, Section, useAction } from './ui'

const levelOf = (s) => (s >= 0.6 ? 'SEVERE' : s >= 0.4 ? 'HIGH' : s >= 0.2 ? 'MODERATE' : 'LOW')
const bboxOf = (coords) => [[Math.min(...coords.map((p) => p[0])), Math.min(...coords.map((p) => p[1]))],
  [Math.max(...coords.map((p) => p[0])), Math.max(...coords.map((p) => p[1]))]]

function FloodZones({ hazards, severity, emergency, refresh, onSelect, onFly, onDrawHazard, selected }) {
  const { busy, error, run } = useAction(refresh)
  const [msg, setMsg] = useState(null)
  const live = Object.fromEntries((severity?.zones || []).map((z) => [z.hazard_zone_id, z]))
  const list = [...(hazards || [])].sort((a, b) => b.severity - a.severity)
  const differs = list.filter((h) => live[h.id] && Math.abs(live[h.id].score - h.severity) >= 0.01).length
  const apply = () => window.confirm('Write the live suggested severity into every hazard zone? Allocation and rescue scores will use the new values.') &&
    run(async () => {
      const r = await api('POST', '/api/hazards/apply-suggested-severity')
      setMsg(`Updated ${r.zones.length} zone(s) at ${fmtIST(r.at)}`)
    })
  return (
    <Section title={`Official flood zones (${list.length})`} right={emergency && (
      <button className="btn sm" onClick={onDrawHazard}><Icon name="hazard" size={13} /> Draw new hazard</button>
    )}>
      {!emergency && <Empty>No active emergency.</Empty>}
      {list.length > 0 && (
        <>
          <button className="btn primary wide" disabled={busy} onClick={apply}>
            <Icon name="refresh" size={14} /> Apply suggested severity{differs ? ` (${differs} differ)` : ''}
          </button>
          <p className="muted small" style={{ margin: 0 }}>
            Officials stay in control: zones only change when you press this. Best applied at the event's peak (Michaung: 4 Dec 17:30); earlier it lowers the zones.
          </p>
        </>
      )}
      {msg && <p className="muted small" style={{ margin: 0 }}>{msg}</p>}
      <ErrorLine error={error} />
      {list.map((h) => {
        const z = live[h.id]
        const isSel = selected?.layer === 'hazards' && String(selected.id) === String(h.id)
        return (
          <div key={h.id} className={`card ${isSel ? 'selected' : ''}`} style={{ cursor: 'pointer' }}
               onClick={() => { onSelect({ layer: 'hazards', id: h.id }); onFly({ kind: 'bounds', bounds: bboxOf(h.area.coordinates[0]) }) }}>
            <div className="card-head">
              <div className="grow">
                <div className="card-title">{h.name || `Zone ${h.id}`}</div>
                <div className="card-sub">{h.kind} · set by {h.source}</div>
              </div>
              <Level level={levelOf(h.severity)} score={h.severity} />
            </div>
            <Bar value={h.severity} tone={h.severity >= 0.6 ? 'red' : h.severity >= 0.4 ? 'amber' : 'blue'} marker={z?.score} />
            {z && <div className="card-sub">Live suggestion <b className="num">{Math.round(z.score * 100)}%</b> {z.level} (marker) · {z.reasons[0] || 'no warning signs yet'}</div>}
          </div>
        )
      })}
    </Section>
  )
}

function AreaSeverity({ severity }) {
  const cells = severity?.cells || []
  return (
    <Section title="Area severity (weather grid)" right={<span className="muted small">rain · gusts · rivers</span>}>
      <div className="summary">
        {['SEVERE', 'HIGH', 'MODERATE', 'LOW'].map((l) => (
          <div key={l} style={{ borderTopColor: LEVEL_COLORS[l] }}><b>{cells.filter((c) => c.level === l).length}</b><span>{l.toLowerCase()}</span></div>
        ))}
      </div>
      {severity?.worst && <p className="small" style={{ margin: 0 }}>Worst cell {severity.worst.name}: <Level level={severity.worst.level} score={severity.worst.score} /> {severity.worst.reasons[0]}</p>}
    </Section>
  )
}

function Cyclone({ storm, onShowTrack }) {
  const s = storm?.latest
  return (
    <Section title="Cyclone" right={<button className="link" onClick={onShowTrack}>Show track</button>}>
      {!s ? <Empty>No cyclone on record yet at this replay time.</Empty> : (
        <div className="card">
          <div className="card-head">
            <Icon name="wind" size={18} />
            <div className="grow">
              <div className="card-title">{storm.storm}</div>
              <div className="card-sub">{IMD_GRADES[s.grade] || (s.grade || 'Low pressure area')} · {fmtIST(s.at)}</div>
            </div>
            <Badge tone="violet">{s.grade || 'LOW'}</Badge>
          </div>
          <div className="telecard">
            <div><b>{s.wind_kt ?? '-'}<small> kt</small></b><span>{s.wind_kmh ?? '-'} km/h wind</span></div>
            <div><b>{s.pressure_hpa ?? '-'}</b><span>hPa pressure</span></div>
            <div><b>{s.dist_to_chennai_km}<small> km</small></b><span>from Chennai</span></div>
          </div>
          <div className="card-sub">Source: IBTrACS ({s.agency === 'newdelhi' ? 'IMD New Delhi' : 'JTWC'})</div>
        </div>
      )}
    </Section>
  )
}

function Rivers({ rivers }) {
  const list = rivers?.rivers || []
  return (
    <Section title="River gauges (GloFAS)">
      {list.length === 0 && <Empty>No river data loaded.</Empty>}
      <div className="card">
        {list.map((r) => {
          const x = r.times_normal ?? 0
          const tone = x >= 10 ? 'red' : x >= 3 ? 'amber' : 'blue'
          return (
            <div key={r.id} className="river-row" title={r.note}>
              <div className="top"><span>{r.name}</span><Badge tone={tone}>{r.times_normal ?? '-'}× normal</Badge></div>
              <Bar value={Math.log10(Math.max(x, 1)) / Math.log10(50)} tone={tone} />
              <div className="card-sub num">{r.discharge_m3s ?? '-'} m³/s now · normal {r.normal_m3s} m³/s</div>
            </div>
          )
        })}
      </div>
    </Section>
  )
}

export function IntelTab(props) {
  return (
    <>
      <FloodZones {...props} />
      <AreaSeverity severity={props.severity} />
      <Cyclone storm={props.storm} onShowTrack={props.onShowTrack} />
      <Rivers rivers={props.rivers} />
      <footer className="note">DEMO data: shelters, flood zones and road corridors are approximate. Weather: Open-Meteo (ECMWF IFS). Rivers: GloFAS. Track: IBTrACS.</footer>
    </>
  )
}
