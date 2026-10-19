// Zone 1: brand + emergency state, live reconciliation KPIs, storm telemetry, camera and access.
import { useState } from 'react'
import { DEFAULT_KEY, api, checkKey } from './api'
import { ScenarioMenu } from './LivePanels'
import { ConfirmButton, ErrorLine, Icon, useAction } from './ui'

function EmergencyPill({ emergency, loading, onDeclare, refresh }) {
  const { busy, run } = useAction(refresh)
  if (loading) {
    return <div className="em-pill"><span className="pulse off" /><span className="em-text">Connecting…</span></div>
  }
  if (!emergency) {
    return (
      <div className="em-pill">
        <span className="pulse off" />
        <span className="em-text">No emergency declared</span>
        <button className="em-btn" onClick={onDeclare}>Declare</button>
      </div>
    )
  }
  return (
    <div className="em-pill on" title={emergency.name}>
      <span className="pulse" />
      <span className="em-text">EMERGENCY ACTIVE<span>: {emergency.name.replace(' (DEMO replay)', '')}</span></span>
      <ConfirmButton className="em-btn" disabled={busy} confirmLabel="Confirm end" title={`End "${emergency.name}": location tracking stops; stored locations are deleted 30 days later`}
                     onConfirm={() => run(() => api('POST', `/api/emergencies/${emergency.id}/end`))}>End</ConfirmButton>
    </div>
  )
}

function Kpi({ label, short, value, sub, tone = '', onClick, title }) {
  return (
    <button className={`kpi ${tone}`} onClick={onClick} title={`${label}: ${title || value}`}>
      <span className="kpi-label"><span className="long">{label}</span><span className="short">{short}</span></span>
      <span className="kpi-value num">{value}{sub && <small>{sub}</small>}</span>
    </button>
  )
}

function AccessPill({ officialKey, onKey }) {
  const [open, setOpen] = useState(false)
  const [value, setValue] = useState(DEFAULT_KEY)
  const [bad, setBad] = useState(false)
  const { busy, error, run } = useAction()
  const unlock = () => run(async () => {
    const ok = await checkKey(value)
    setBad(!ok)
    if (ok) {
      onKey(value)
      setOpen(false)
    }
  })
  return (
    <>
      <button className={`access ${officialKey ? 'on' : 'off'}`} onClick={() => setOpen(!open)}>
        <Icon name={officialKey ? 'unlock' : 'lock'} size={14} />
        {officialKey ? 'Official access' : 'Unlock'}
      </button>
      {open && (
        officialKey ? (
          <div className="popover">
            <h4>Official access is on</h4>
            <p>You can act and see names, phone numbers and locations. Lock when you leave the console.</p>
            <button className="btn" onClick={() => { onKey(''); setOpen(false) }}><Icon name="lock" size={14} /> Lock console</button>
          </div>
        ) : (
          <form className="popover" onSubmit={(e) => { e.preventDefault(); unlock() }}>
            <h4>Official passcode</h4>
            <p>Unlocks actions and personal data (names, phones, live locations).</p>
            <input className="input" type="password" value={value} autoFocus aria-label="Official passcode"
                   onChange={(e) => { setValue(e.target.value); setBad(false) }} />
            {bad && <span className="error-line">Wrong passcode</span>}
            <button className="btn primary" disabled={busy || !value}><Icon name="unlock" size={14} /> Unlock</button>
            <ErrorLine error={error} />
          </form>
        )
      )}
    </>
  )
}

export default function TopBar({ data, live, scenario, officialKey, onKey, onTab, onFit, onDeclare, refresh, onSwitched }) {
  const rec = data.recon
  const n = rec?.counts || {}
  const total = rec?.total || 0
  const pct = (x) => (total ? `${Math.round((x / total) * 100)}%` : '')
  const worst = data.severity?.worst
  const wind = data.storm?.latest?.wind_kt
  const rain = Math.max(0, ...(data.weather?.points || []).map((p) => p.rain_24h_mm || 0))
  const river = (data.rivers?.rivers || []).reduce((best, r) => ((r.times_normal ?? 0) > (best?.times_normal ?? 0) ? r : best), null)

  return (
    <header className="topbar">
      <div className="brand">
        <div className="brand-mark"><Icon name="shield" size={15} /></div>
        <span className="brand-name">SURAKSHA SETU</span>
        <span className="brand-tag">COMMAND CENTER</span>
      </div>
      <EmergencyPill emergency={data.emergency} loading={data.clock === undefined} onDeclare={onDeclare} refresh={refresh} />

      <nav className="kpis" aria-label="Live reconciliation">
        {scenario?.id === 'live' ? (
          <>
            <Kpi label="GAUGES NORMAL" short="NORMAL" tone="green" value={live?.summary.gauges.NORMAL ?? '-'} onClick={() => onTab('live')} title="River gauges at normal flow" />
            <Kpi label="GAUGES WARNING" short="WARNING" tone="amber" value={live?.summary.gauges.WARNING ?? '-'} onClick={() => onTab('live')} />
            <Kpi label="DANGER / EXTREME" short="DANGER+" tone="red"
                 value={live ? `${live.summary.gauges.DANGER} / ${live.summary.gauges.EXTREME_DANGER}` : '-'} onClick={() => onTab('live')} />
            <Kpi label="MAX WIND" short="MAX WIND" value={live?.summary.max_wind_kt != null ? Math.round(live.summary.max_wind_kt) : '-'} sub="kt" title="Strongest wind on the India grid now" />
            <Kpi label="MAX RAIN 24 H" short="RAIN 24 H" value={live?.summary.max_rain_24h_mm != null ? Math.round(live.summary.max_rain_24h_mm) : '-'} sub="mm" title="Most rain in the last 24 h on the India grid" />
          </>
        ) : scenario && !scenario.tactical && !(rec?.total) ? (
          <>
            {scenario.metrics.peak_wind_kt
              ? <Kpi label="PEAK WIND" short="WIND" value={Math.round(scenario.metrics.peak_wind_kt)} sub="kt" title="Peak sustained wind on the IBTrACS track" />
              : <Kpi label="PEAK GUST" short="GUST" value={scenario.metrics.max_gust_kt ?? '-'} sub="kt" title="Strongest gust on the weather grid (no cyclone track)" />}
            <Kpi label="WETTEST DAY" short="RAIN / DAY" tone="amber" value={scenario.metrics.max_daily_rain_mm ?? '-'} sub="mm" title="Most rain in one day at one grid point" />
            <Kpi label="PEAK RIVER" short="RIVER" tone="red" value={scenario.metrics.peak_river ? `${scenario.metrics.peak_river.times_normal}×` : '-'}
                 title={scenario.metrics.peak_river?.name} onClick={() => onTab('intel')} />
            <Kpi label="SHELTERS" short="SHELTERS" tone="green" value={scenario.metrics.shelters ?? 0} onClick={() => onTab('shelters')} />
            <Kpi label="HAZARD ZONES" short="ZONES" value={data.hazards?.length ?? 0} onClick={() => onTab('intel')} />
          </>
        ) : rec ? (
          <>
            <Kpi label="REGISTERED" short="TOTAL" value={total.toLocaleString('en-IN')}
                 sub={`${rec.households ?? '-'} hh`}
                 title={`${rec.households} households; ${rec.split_groups?.length || 0} families split between safe and not safe`} />
            <Kpi label="IN SHELTERS" short="SHELTER" tone="green" value={(n.in_shelter || 0).toLocaleString('en-IN')} sub={pct(n.in_shelter || 0)}
                 onClick={() => onTab('shelters')} title="Checked in at a shelter (open Shelters tab)" />
            <Kpi label="SAFE ELSEWHERE" short="SAFE" tone="teal" value={n.safe_elsewhere || 0} sub={pct(n.safe_elsewhere || 0)} />
            <Kpi label="NEEDS RESCUE" short="RESCUE" tone="red" value={n.needs_rescue || 0} sub={pct(n.needs_rescue || 0)}
                 onClick={() => onTab('rescue')} title="Open the rescue queue" />
            <Kpi label="UNACCOUNTED / WATCH" short="UNACC / WATCH" tone="amber" value={`${n.unaccounted || 0} / ${n.watch || 0}`}
                 title="Unaccounted: not heard from or still moving. Watch: at risk, not yet rescue." />
          </>
        ) : <span className="muted small">{data.clock === undefined ? '' : officialKey ? 'No active emergency' : 'Unlock to see live reconciliation'}</span>}
      </nav>

      <div className="telemetry" aria-label="Storm telemetry at replay time">
        {worst && <span className={`tele`} title="Worst grid cell right now"><Icon name="gauge" size={14} /><span className={`badge level-${worst.level.toLowerCase()}`}>{worst.level}</span></span>}
        <span className="tele num" title="Cyclone max sustained wind (IBTrACS)"><Icon name="wind" size={14} />{wind ?? '-'}<small>kt</small></span>
        <span className="tele num" title="Highest 24 h rain at any grid point"><Icon name="rain" size={14} />{Math.round(rain)}<small>mm</small></span>
        <span className="tele num" title={river ? `${river.name}: ${river.discharge_m3s} m³/s` : 'Rivers'}>
          <Icon name="river" size={14} />{river?.times_normal ?? '-'}×<small>{river ? river.name.split(' ')[0] : ''}</small>
        </span>
      </div>

      <div className="top-actions">
        <ScenarioMenu scenarios={data.scenarios} officialKey={officialKey} onSwitched={onSwitched} />
        <button className="btn-ghost" onClick={onFit} title="Fit the current region"><Icon name="fit" size={14} />
          <span className="label">{scenario?.id === 'live' ? 'Fit India' : 'Fit region'}</span></button>
        <AccessPill officialKey={officialKey} onKey={onKey} />
      </div>
    </header>
  )
}
