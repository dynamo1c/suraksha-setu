// Live All-India monitor and past-disaster pieces: scenario menu, region chips, live bar,
// river-gauge list, gauge forecast chart and the archive scenario card.
import { useEffect, useState } from 'react'
import { GAUGE_COLORS, GAUGE_LABEL, GAUGE_RANK, REGIONS, TREND_ARROW, api, fmtIST } from './api'
import { WEATHER_LAYERS } from './WeatherOverlay'
import { Badge, Empty, ErrorLine, Icon, Section, useAction } from './ui'

const fmtQ = (q) => (q === null || q === undefined ? '-' : q >= 1000 ? `${(q / 1000).toFixed(1)}k` : q >= 10 ? Math.round(q) : q.toFixed(1))
const fmtX = (x) => (x === null || x === undefined ? '-' : x < 0.1 ? '<0.1' : x)
const SEV_TONE = { NORMAL: 'green', WARNING: 'amber', DANGER: 'amber', EXTREME_DANGER: 'red' }

export function metricLine(m) {
  if (!m) return ''
  const bits = []
  if (m.peak_wind_kt) bits.push(`${Math.round(m.peak_wind_kt)} kt peak`)
  if (m.max_daily_rain_mm) bits.push(`${m.max_daily_rain_mm} mm/day`)
  if (m.peak_river) bits.push(`${m.peak_river.name.split(' (')[0]} ${m.peak_river.times_normal}×`)
  if (m.citizens) bits.push(`${m.citizens} citizens`)
  return bits.join(' · ')
}

// ---------- top bar: mode badge + past disasters ----------

export function ScenarioMenu({ scenarios, officialKey, onSwitched }) {
  const [open, setOpen] = useState(false)
  const { busy, error, run } = useAction()
  const list = scenarios?.scenarios || []
  const cur = list.find((s) => s.id === scenarios?.current)
  const live = scenarios?.current === 'live'
  const pick = (s) => run(async () => {
    await api('POST', '/api/scenarios/select', { id: s.id })
    setOpen(false)
    onSwitched(s)
  })
  return (
    <div className="scen">
      <button className={`scen-btn ${live ? 'live' : 'sim'}`} onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className={`pulse ${live ? 'green' : ''}`} />
        <span className="scen-label">{live ? 'LIVE INDIA MONITOR' : <><span className="scen-pre">SIMULATION: </span>{cur ? `${cur.short} (${cur.when})` : '…'}</>}</span>
        <Icon name="chevronDown" size={14} />
      </button>
      {open && (
        <div className="popover scen-menu">
          <div className="scen-head">LIVE OPERATIONS</div>
          {list.filter((s) => s.id === 'live').map((s) => (
            <button key={s.id} className={`scen-item ${s.id === scenarios.current ? 'on' : ''}`} disabled={busy} onClick={() => pick(s)}>
              <span className="pulse green" />
              <span className="grow"><b>{s.name}</b><small>Real time today · wind, rain, gusts, pressure · 20 river gauges</small></span>
            </button>
          ))}
          <div className="scen-head">PAST DISASTERS · CLICK TO SIMULATE</div>
          {list.filter((s) => s.id !== 'live').map((s, i) => (
            <button key={s.id} className={`scen-item ${s.id === scenarios.current ? 'on' : ''}`} disabled={busy || !s.ready} onClick={() => pick(s)}
                    title={s.ready ? s.summary : 'Not loaded yet: run scripts/seed_demo.py'}>
              <span className="scen-num num">{i + 1}</span>
              <span className="grow">
                <b>{s.name} <span className="muted">({s.when})</span></b>
                <small>{metricLine(s.metrics) || (s.metrics?.data_loaded ? '' : 'data not loaded: scripts/load_archive.py')}</small>
                {s.tactical && <small className="scen-tac">Full Phase-2 simulation: shelters, road risk, citizens, rescue</small>}
              </span>
              <Badge tone={s.badge === 'EXTREME' ? 'red' : 'amber'}>{s.badge}</Badge>
            </button>
          ))}
          {!officialKey && <p className="small muted">Switching modes needs official access (top right).</p>}
          <ErrorLine error={error} />
        </div>
      )}
    </div>
  )
}

// ---------- map: region focus chips ----------

export function RegionChips({ onFly, shelters }) {
  return (
    <div className="float region-chips" role="group" aria-label="Region focus">
      {REGIONS.map(([k, label, bounds]) => (
        <button key={k} className="chip" onClick={() => onFly({ kind: 'bounds', bounds: [[bounds[0], bounds[1]], [bounds[2], bounds[3]]] })}>
          {k === 'chennai' ? `${label} (${shelters} shelters)` : label}
        </button>
      ))}
    </div>
  )
}

// ---------- bottom: live hydromet bar ----------

const STATUS_TEXT = { live: 'live', cached: 'cached (feed down)', snapshot: 'offline snapshot', unavailable: 'unavailable' }

/** Wall clock that re-renders every `ms` (the live overview itself only changes when feeds refresh). */
function useNow(ms) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms)
    return () => clearInterval(t)
  }, [ms])
  return now
}

export function LiveBar({ live, layer, onChennai, onMichaung, canSimulate }) {
  const c = live?.summary?.gauges || {}
  const now = useNow(20000)
  return (
    <div className="float replay livebar" aria-label="Live hydromet">
      <div className="replay-top">
        <span className="badge tone-green"><span className="pulse green" />LIVE</span>
        <span className="replay-time">{fmtIST(new Date(now).toISOString())}</span>
        <span className="small muted livebar-status">weather {STATUS_TEXT[live?.status?.weather] || '…'} · rivers {STATUS_TEXT[live?.status?.floods] || '…'}
          {live?.status?.google_flood_api !== 'off' && live?.status?.google_flood_api ? ` · Google Flood Hub ${live.status.google_flood_api}` : ''}</span>
        <span className="gauge-sum num">
          {['NORMAL', 'WARNING', 'DANGER', 'EXTREME_DANGER'].map((s) => (
            <span key={s} title={GAUGE_LABEL[s]}><i style={{ background: GAUGE_COLORS[s] }} />{c[s] ?? 0}</span>
          ))}
          <span className="muted">gauges</span>
        </span>
      </div>
      <div className="replay-top">
        <span className="small"><b>{WEATHER_LAYERS[layer]?.label || 'Weather off'}</b> layer</span>
        <button className="btn sm" onClick={onChennai} title="Zoom to Chennai tactical command"><Icon name="target" size={13} /> Chennai tactical command</button>
        <button className="btn sm primary" disabled={!canSimulate} onClick={onMichaung} title={canSimulate ? 'Run the Cyclone Michaung simulation' : 'Needs official access'}>
          <Icon name="activity" size={13} /> Run Michaung simulation
        </button>
      </div>
    </div>
  )
}

// ---------- right dock: live India tab ----------

export function LiveTab({ live, onSelect, onFly, selected }) {
  const [q, setQ] = useState('')
  if (!live) return <Empty>Loading live feeds…</Empty>
  const needle = q.trim().toLowerCase()
  const gauges = [...live.gauges]
    .filter((g) => !needle || `${g.river} ${g.name} ${g.state}`.toLowerCase().includes(needle))
    .sort((a, b) => (GAUGE_RANK[b.forecast_severity] - GAUGE_RANK[a.forecast_severity]) || (GAUGE_RANK[b.severity] - GAUGE_RANK[a.severity]) ||
      ((b.ratio_to_normal || 0) - (a.ratio_to_normal || 0)))
  // Extremes over India and its seas only (the grid box also covers Tibet, Nepal, Pakistan).
  const pts = (live.grid?.points || []).filter((p) => p.india !== false)
  const top = (k) => [...pts].sort((a, b) => (b[k] || 0) - (a[k] || 0))[0]
  const wind = top('wind_kt'), rain = top('rain_24h_mm')
  return (
    <>
      <div className="summary">
        {['NORMAL', 'WARNING', 'DANGER', 'EXTREME_DANGER'].map((s) => (
          <div key={s} style={{ borderTopColor: GAUGE_COLORS[s] }}><b>{live.summary.gauges[s] ?? 0}</b><span>{GAUGE_LABEL[s]}</span></div>
        ))}
      </div>
      {wind && (
        <div className="telecard">
          <div style={{ cursor: 'pointer' }} onClick={() => onFly({ kind: 'point', lat: wind.lat, lon: wind.lon, zoom: 6 })}>
            <b>{Math.round(wind.wind_kt)}<small> kt</small></b><span title="Open-Meteo forecast model, 3° grid over India and its seas">strongest wind (model) · {wind.lat}°N {wind.lon}°E</span></div>
          <div style={{ cursor: 'pointer' }} onClick={() => onFly({ kind: 'point', lat: rain.lat, lon: rain.lon, zoom: 6 })}>
            <b>{Math.round(rain.rain_24h_mm)}<small> mm</small></b><span title="Open-Meteo forecast model, 3° grid over India and its seas">most rain 24 h (model) · {rain.lat}°N {rain.lon}°E</span></div>
          <div><b>{Math.round(Math.min(...pts.map((p) => p.pressure_hpa || 9999)))}<small> hPa</small></b><span>lowest pressure (model)</span></div>
        </div>
      )}
      <Section title={`River gauges · ${live.gauges.length}`} right={<span className="muted small">GloFAS v4 · 7-day forecast</span>}>
        <div className="input row" style={{ gap: 6, padding: '0 8px' }}>
          <Icon name="search" size={14} />
          <input style={{ border: 'none', outline: 'none', flex: 1, minWidth: 0 }} value={q} placeholder="Search river, city or state" onChange={(e) => setQ(e.target.value)} />
        </div>
        {gauges.map((g) => {
          const isSel = selected?.layer === 'gauges' && selected.id === g.id
          return (
            <div key={g.id} className={`card ${isSel ? 'selected' : ''}`} style={{ cursor: 'pointer' }}
                 onClick={() => { onSelect({ layer: 'gauges', id: g.id }); onFly({ kind: 'point', lat: g.lat, lon: g.lon, zoom: 9 }) }}>
              <div className="card-head">
                <i className="gauge-dot" style={{ background: GAUGE_COLORS[g.severity] }} />
                <div className="grow">
                  <div className="card-title">{g.river} · {g.name}</div>
                  <div className="card-sub num">{g.state} · {fmtQ(g.current_discharge_cms)} m³/s · {fmtX(g.ratio_to_normal)}× normal
                    {g.forecast_severity !== g.severity && <> · 7-day <b style={{ color: GAUGE_COLORS[g.forecast_severity] }}>{GAUGE_LABEL[g.forecast_severity].toLowerCase()}</b></>}</div>
                </div>
                <span className="trend" title={g.trend}>{TREND_ARROW[g.trend]}</span>
                <Badge tone={SEV_TONE[g.severity]}>{GAUGE_LABEL[g.severity]}</Badge>
              </div>
              <Sparkline g={g} />
            </div>
          )
        })}
      </Section>
      <footer className="note">
        Live weather: Open-Meteo forecast API. Rivers: GloFAS v4 via Open-Meteo. Warning / danger levels are percentiles of each
        gauge’s own 2023–24 GloFAS record (p90 / p98 / p99.8), not CWC danger marks.
        {live.sources?.google ? ' Google Flood Hub gauges are added when GOOGLE_FLOOD_API_KEY is set.' : ''}
      </footer>
    </>
  )
}

// ---------- gauge charts ----------

function series(g) {
  return [...(g.past_3d || []).map((p) => ({ ...p, past: true })), ...(g.forecast_7d || []).map((p) => ({ ...p, past: false }))]
}

function Sparkline({ g }) {
  const pts = series(g).filter((p) => p.discharge_cms !== null)
  if (pts.length < 2) return null
  const W = 360, H = 30
  const max = Math.max(...pts.map((p) => p.discharge_cms), g.warning_level_cms * 0.5, 1)
  const x = (i) => (i / (pts.length - 1)) * W
  const y = (q) => H - 2 - (q / max) * (H - 4)
  const d = pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.discharge_cms).toFixed(1)}`).join(' ')
  const today = pts.findIndex((p) => !p.past)
  return (
    <svg className="spark" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
      {g.warning_level_cms <= max && <line x1="0" x2={W} y1={y(g.warning_level_cms)} y2={y(g.warning_level_cms)} className="th-warn" />}
      {today > 0 && <line x1={x(today)} x2={x(today)} y1="0" y2={H} className="today" />}
      <path d={d} className="q-line" style={{ stroke: GAUGE_COLORS[g.forecast_severity] }} />
    </svg>
  )
}

/** 7-day discharge forecast with dashed warning / danger / extreme lines (inspector). */
export function GaugeChart({ g }) {
  const pts = series(g).filter((p) => p.discharge_cms !== null)
  if (pts.length < 2) return <Empty>No forecast series.</Empty>
  const W = 380, H = 170, L = 44, R = 8, T = 10, B = 22
  const peak = Math.max(...pts.map((p) => p.discharge_cms))
  const top = Math.max(peak * 1.15, Math.min(g.danger_level_cms * 1.1, Math.max(peak * 3, g.warning_level_cms * 1.1)))
  const x = (i) => L + (i / (pts.length - 1)) * (W - L - R)
  const y = (q) => T + (1 - Math.min(q / top, 1)) * (H - T - B)
  const line = (from, to) => pts.slice(from, to + 1).map((p, k) => `${k ? 'L' : 'M'}${x(from + k).toFixed(1)},${y(p.discharge_cms).toFixed(1)}`).join(' ')
  const today = Math.max(pts.findIndex((p) => !p.past), 0)
  const area = `${line(today, pts.length - 1)} L${x(pts.length - 1)},${y(0)} L${x(today)},${y(0)} Z`
  const levels = [['normal', g.normal_discharge_cms, 'th-normal'], ['warning', g.warning_level_cms, 'th-warn'],
    ['danger', g.danger_level_cms, 'th-danger'], ['extreme', g.extreme_level_cms, 'th-extreme']].filter(([, v]) => v <= top)
  return (
    <svg className="gauge-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${g.river} discharge forecast`}>
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line x1={L} x2={W - R} y1={y(top * f)} y2={y(top * f)} className="grid" />
          <text x={L - 4} y={y(top * f) + 3} className="axis" textAnchor="end">{fmtQ(top * f)}</text>
        </g>
      ))}
      {levels.map(([k, v, cls]) => (
        <g key={k}>
          <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} className={cls} />
          <text x={W - R - 2} y={y(v) - 3} className={`axis lvl ${cls}`} textAnchor="end">{k} {fmtQ(v)}</text>
        </g>
      ))}
      <path d={area} className="q-area" style={{ fill: GAUGE_COLORS[g.forecast_severity] }} />
      <path d={line(0, today)} className="q-past" />
      <path d={line(today, pts.length - 1)} className="q-fc" style={{ stroke: GAUGE_COLORS[g.forecast_severity] }} />
      <line x1={x(today)} x2={x(today)} y1={T} y2={H - B} className="today" />
      {pts.map((p, i) => (i % 2 === 0 || i === pts.length - 1) && (
        <text key={p.date} x={x(i)} y={H - 6} className="axis" textAnchor="middle">{p.date.slice(8)}/{p.date.slice(5, 7)}</text>
      ))}
      <text x={x(today) + 3} y={T + 9} className="axis">today</text>
    </svg>
  )
}

export function GaugeBody({ g }) {
  return (
    <>
      <div className="row">
        <Badge tone={SEV_TONE[g.severity]}>{GAUGE_LABEL[g.severity]}</Badge>
        <span className="trend">{TREND_ARROW[g.trend]} {g.trend.toLowerCase()}</span>
        <Badge tone="blue">{g.source}</Badge>
      </div>
      <div className="kv">
        <div><span>Now</span><b>{fmtQ(g.current_discharge_cms)}</b></div>
        <div><span>× normal</span><b>{fmtX(g.ratio_to_normal)}</b></div>
        <div><span>7-day peak</span><b style={{ color: GAUGE_COLORS[g.forecast_severity] }}>{fmtQ(g.forecast_peak_cms)}</b></div>
      </div>
      <GaugeChart g={g} />
      <div className="card-sub num">m³/s · normal {fmtQ(g.normal_discharge_cms)} · warning {fmtQ(g.warning_level_cms)} · danger {fmtQ(g.danger_level_cms)} · extreme {fmtQ(g.extreme_level_cms)}</div>
      <div className="card-sub">Levels: {g.thresholds_basis}.</div>
    </>
  )
}

// ---------- right dock: archive scenario card ----------

export function ScenarioCard({ s, refresh, onFly }) {
  const { busy, error, run } = useAction(refresh)
  const [msg, setMsg] = useState(null)
  if (!s || s.id === 'live') return null
  const [w, so, e, n] = s.bbox
  return (
    <Section title="Past disaster replay">
      <div className="card">
        <div className="card-head">
          <div className="grow">
            <div className="card-title">{s.name}</div>
            <div className="card-sub">{s.when} · real {s.storm ? 'IBTrACS track, ' : ''}Open-Meteo weather and GloFAS river data; approximate DEMO zones</div>
          </div>
          <Badge tone={s.badge === 'EXTREME' ? 'red' : 'amber'}>{s.badge}</Badge>
        </div>
        <p className="small" style={{ margin: 0 }}>{s.summary}</p>
        <div className="telecard">
          {s.metrics.peak_wind_kt
            ? <div><b>{Math.round(s.metrics.peak_wind_kt)}<small> kt</small></b><span>peak wind (track)</span></div>
            : <div><b>{s.metrics.max_gust_kt ?? '-'}<small> kt</small></b><span>strongest gust</span></div>}
          <div><b>{s.metrics.max_daily_rain_mm ?? '-'}<small> mm</small></b><span>wettest day, one grid point</span></div>
          <div><b>{s.metrics.peak_river?.times_normal ?? '-'}<small>×</small></b><span>{s.metrics.peak_river?.name || 'river'} vs normal</span></div>
        </div>
        <div className="card-actions">
          <button className="btn sm" onClick={() => onFly({ kind: 'bounds', bounds: [[w, so], [e, n]] })}><Icon name="fit" size={13} /> Fit region</button>
          {s.deployable && (
            <button className="btn sm primary" disabled={busy} onClick={() => run(async () => {
              const r = await api('POST', `/api/scenarios/${s.id}/deploy`)
              setMsg(r.created ? `${r.created} DEMO shelters deployed and allocation run` : 'Shelters already deployed')
            })}><Icon name="shelter" size={13} /> Deploy tactical shelters here</button>
          )}
        </div>
        {msg && <p className="muted small" style={{ margin: 0 }}>{msg}</p>}
        {!s.tactical && <p className="muted small" style={{ margin: 0 }}>Simulated citizens exist for Cyclone Michaung only; here officials can draw zones, mark roads, add shelters and use SMS / sensors on the archived event.</p>}
        <ErrorLine error={error} />
      </div>
    </Section>
  )
}
