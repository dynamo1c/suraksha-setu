// Hover cards for everything on the map: what it is and the numbers that matter, without
// clicking. The card follows the cursor; a pulsing ring marks the item it describes.
import { GAUGE_COLORS, GAUGE_LABEL, LEVEL_COLORS, PERSON_COLORS, REPORT_LABEL, TREND_ARROW, fmtIST, lowSupplies, shelterFill, timeIST } from './api'
import { KIND_LABEL } from './Facilities'

const fmt = (n) => (n === null || n === undefined ? '—' : Math.round(n).toLocaleString('en-IN'))
const SUPPLY = { ok: 'ok', low: 'LOW', out: 'OUT', unknown: '?' }

/** Builds the card for a hovered map feature, from the live data (not just the tile properties). */
export function hoverInfo(layer, props, data, mode) {
  const find = (list) => (list || []).find((x) => String(x.id) === String(props.id))
  if (layer === 'shelters') {
    const s = find(data.shelters)
    if (!s) return null
    const fill = shelterFill(s)
    const low = lowSupplies(s)
    const n = s.needs?.assigned || {}
    return {
      kind: { official: 'OFFICIAL SHELTER', building: 'SHELTER (OPENED BUILDING)', camp: 'RELIEF CAMP (TEMPORARY)' }[s.kind] || 'SHELTER',
      title: s.name.replace(/^DEMO /, ''), tone: s.status === 'standby' ? 'green' : s.status === 'closed' ? 'red' : fill >= 1 ? 'red' : fill > 0.8 ? 'amber' : 'blue',
      badges: [[s.status.toUpperCase(), s.status === 'open' ? 'green' : s.status === 'standby' ? 'neutral' : 'red'], s.hazard >= 0.4 && ['IN HAZARD ZONE', 'amber']],
      bar: { value: fill, label: `${fmt(s.assigned)} allocated · ${fmt(s.checked_in)} inside · ${fmt(s.capacity)} places` },
      rows: [
        ['Pincode', s.pincode || '—'],
        ['Special needs', `${n.elderly || 0} elderly · ${n.disabled || 0} disabled · ${n.pregnant || 0} pregnant`],
        ['Supplies', ['food', 'water', 'medical', 'power'].map((k) => `${k} ${SUPPLY[s.supplies?.[k] || 'unknown']}`).join(' · ')],
        low.length ? ['Short of', low.join(', ')] : null,
      ],
      hint: s.status === 'standby' ? (mode === 'shelter' ? 'Click to open it for this emergency' : 'Standby: open it from Add shelter or the Shelters tab')
        : mode === 'shelter' ? 'Already open: click for its card' : 'Click to manage: capacity, supplies, close / reopen',
    }
  }
  if (layer === 'facilities') {
    const f = find(data.facilities)
    if (!f) return null
    const hosp = f.kind === 'hospital' || f.kind === 'clinic'
    return {
      kind: hosp ? 'HOSPITAL' : f.designated ? 'OFFICIAL SHELTER (NOT ACTIVE)' : 'POSSIBLE SHELTER', title: f.name || KIND_LABEL[f.kind],
      tone: hosp ? 'red' : f.designated ? 'green' : 'neutral',
      badges: [[KIND_LABEL[f.kind], hosp ? 'red' : 'neutral'], f.designated && ['OFFICIAL LIST', 'green'], f.emergency && ['EMERGENCY DEPT', 'red'],
        f.hazard >= 0.4 && ['IN HAZARD ZONE', 'amber']],
      rows: [
        [hosp ? 'Beds' : 'Est. capacity', f.capacity ? `${fmt(f.capacity)}${hosp ? '' : ' people'}` : 'not known'],
        !hosp && f.capacity_basis ? ['How estimated', f.capacity_basis] : null,
        f.area_m2 ? ['Floor / site area', `${fmt(f.area_m2)} m²`] : null,
        (f.address || f.district) ? ['Address', [f.address, f.district].filter(Boolean).join(', ')] : null,
        f.pincode ? ['Pincode', f.pincode] : null,
        f.phone ? ['Phone', f.phone] : null,
        ['Source', f.source === 'osm' ? 'OpenStreetMap' : f.source === 'manual' ? 'added by an official' : `official list${f.list_name ? `: ${f.list_name}` : ''}`],
      ],
      hint: hosp ? (mode === 'shelter' ? 'Hospitals stay hospitals: not used as shelters' : 'Click for details') : mode === 'shelter' ? 'Click to open it as a shelter now (Undo afterwards)' : 'Click to activate as a shelter or add to the official list',
    }
  }
  if (layer === 'tasks') {
    const t = find(data.tasks)
    if (!t) return null
    const sos = t.reasons.some((r) => r.startsWith('SOS'))
    return {
      kind: 'RESCUE TASK', title: `Task #${t.id} · ${t.people.length} ${t.people.length === 1 ? 'person' : 'people'}`, tone: 'red',
      badges: [[`${Math.round(t.priority)} ${sos ? 'SOS' : 'RESCUE'}`, 'red'], [t.status.replace('_', ' ').toUpperCase(), t.status === 'open' ? 'red' : 'blue'],
        t.outage_area && ['OUTAGE CLUSTER', 'amber']],
      rows: [['Households', t.households], t.team ? ['Team', t.team] : null, ...t.reasons.slice(0, 3).map((r) => ['Why', r])],
      hint: 'Click to dispatch a team',
    }
  }
  if (layer === 'people') {
    const p = find(data.people)
    if (!p) return null
    return {
      kind: 'CITIZEN', title: `Citizen #${p.id}`, tone: { RESCUE: 'red', WATCH: 'amber', SAFE: 'green' }[p.status] || 'blue',
      badges: [[p.status, { RESCUE: 'red', WATCH: 'amber', SAFE: 'green' }[p.status] || 'blue']],
      dot: PERSON_COLORS[p.status],
      rows: [['Risk score', p.score], ['Last ping', fmtIST(p.last_ping_at)], ['Battery', p.battery != null ? `${p.battery}%` : '—'],
        ...p.reasons.slice(0, 2).map((r) => ['Why', r])],
    }
  }
  if (layer === 'roads' || layer === 'road-dots' || layer === 'block-lines') {
    const r = find(data.roads)
    if (!r) return null
    const n = (data.changes || []).filter((c) => c.road_block_id === r.id)
    return {
      kind: 'ROAD BLOCK', title: r.road_name || `Road #${r.id}`, tone: r.status === 'flooded' ? 'blue' : r.status === 'risky' ? 'amber' : 'red',
      badges: [[r.status.toUpperCase(), r.status === 'flooded' ? 'blue' : r.status === 'risky' ? 'amber' : 'red'], r.cause && [r.cause.replace('_', ' '), 'neutral']],
      rows: [['Marked', `${timeIST(r.updated_at)} · by ${r.source}`], r.note ? ['Note', r.note] : null,
        ['Rerouted', n.length ? `${n.length} households (${n.reduce((a, c) => a + c.people, 0)} people)` : 'nobody was using it']],
      hint: 'Click to clear or change',
    }
  }
  if (layer === 'risk' || layer === 'risk-blocked') {
    const c = find(data.risk?.corridors)
    if (!c) return null
    return {
      kind: 'AI ROAD FLOOD RISK', title: c.name, tone: c.level === 'LOW' ? 'green' : c.level === 'MODERATE' ? 'amber' : 'red',
      badges: [[`${Math.round(c.score * 100)}% ${c.level}`, c.level === 'LOW' ? 'green' : c.level === 'MODERATE' ? 'amber' : 'red'], c.block_id && ['BLOCKED', 'blue']],
      dot: LEVEL_COLORS[c.level],
      rows: c.reasons.slice(0, 4).map((r) => ['Why', r]),
      hint: 'Click to block this road',
    }
  }
  if (layer === 'hazards' || layer === 'hazards-line') {
    const h = find(data.hazards)
    if (!h) return null
    const z = (data.severity?.zones || []).find((x) => x.hazard_zone_id === h.id)
    return {
      kind: 'HAZARD ZONE', title: h.name, tone: h.severity >= 0.6 ? 'red' : 'amber',
      badges: [[`${Math.round(h.severity * 100)}% ${h.kind}`, h.severity >= 0.6 ? 'red' : 'amber'], h.blocks_routes ? ['BLOCKS ROUTES', 'red'] : ['ROUTES ALLOWED', 'neutral']],
      rows: [['People inside', `${fmt(h.people_inside || 0)} (not yet in a shelter or safe)`],
        z ? ['Live conditions', `${Math.round(z.score * 100)}% ${z.level} · ${z.reasons[0] || 'no warning signs'}`] : null, ['Set by', h.source]],
      hint: 'Click to adjust, reshape or switch route blocking',
    }
  }
  if (layer === 'teams') {
    const t = find(data.teams)
    if (!t) return null
    const st = { available: 'AVAILABLE', busy: 'ON A TASK', off_duty: 'OFF DUTY', backup: 'NEEDS BACKUP', sos: 'TEAM SOS' }[t.status] || t.status
    const seen = t.last_seen_at ? Math.round((Date.now() - new Date(t.last_seen_at).getTime()) / 60000) : null
    return {
      kind: 'RESCUE TEAM', title: t.name, tone: t.status === 'sos' ? 'red' : t.status === 'backup' ? 'amber' : t.status === 'available' ? 'green' : 'blue',
      badges: [[st, t.status === 'sos' ? 'red' : t.status === 'backup' ? 'amber' : 'neutral'], [t.kind.toUpperCase(), 'neutral']],
      rows: [['Tasks', t.tasks.length ? t.tasks.map((x) => `#${x}`).join(', ') : 'none'], ['Members', t.members.map((m) => m.name).join(', ') || '—'],
        ['Last seen', seen === null ? '—' : seen < 1 ? 'just now' : `${seen} min ago`],
        ['Battery', t.members.map((m) => m.battery).filter((b) => b !== null && b !== undefined).map((b) => `${b} %`).join(', ') || '—']],
      hint: 'Rescue tab → Rescue teams: channel, code',
    }
  }
  if (layer === 'reports') {
    const r = find(data.reports)
    if (!r) return null
    return {
      kind: 'CITIZEN REPORT', title: REPORT_LABEL[r.kind] || r.kind, tone: r.status === 'new' ? 'amber' : 'neutral',
      badges: [[r.status.toUpperCase(), r.status === 'new' ? 'amber' : r.status === 'verified' ? 'violet' : 'neutral'], r.source === 'sms' && ['BY SMS', 'blue']],
      rows: [r.note ? ['Note', `"${r.note}"`] : null, r.people ? ['People', r.people] : null, ['From', r.name || `citizen #${r.citizen_id}`],
        ['Reported', timeIST(r.at)]],
      hint: 'Click to verify, make a road block or dismiss',
    }
  }
  if (layer === 'sensors') {
    const n = find(data.sensors)
    if (!n) return null
    return {
      kind: 'FLOOD SENSOR', title: `${n.id} · ${n.name}`, tone: n.road_status === 'flooded' ? 'blue' : 'green',
      badges: [[n.road_status === 'flooded' ? 'ROAD FLOODED' : 'OK', n.road_status === 'flooded' ? 'blue' : 'green']],
      bar: { value: (n.water_cm || 0) / (n.threshold_cm * 1.5), label: `water ${fmt(n.water_cm)} cm · threshold ${n.threshold_cm} cm` },
      rows: [['Last reading', timeIST(n.at)], ['Battery / signal', `${n.battery_v ?? '—'} V · RSSI ${n.rssi ?? '—'}`]],
    }
  }
  if (layer === 'routenet') {
    return {
      kind: 'EVACUATION ROUTE', title: `${props.people} ${props.people === 1 ? 'person' : 'people'} walking this road`, tone: 'blue',
      rows: [['Households', props.units]], hint: 'Switch to Mark road and click it to close it; they are rerouted at once',
    }
  }
  if (layer === 'gauges') {
    const g = (data.live?.gauges || []).find((x) => x.id === props.id)
    if (!g) return null
    return {
      kind: 'RIVER GAUGE (GloFAS MODEL)', title: `${g.river} · ${g.name}`, tone: g.severity === 'NORMAL' ? 'green' : 'amber',
      badges: [[GAUGE_LABEL[g.severity], g.severity === 'NORMAL' ? 'green' : 'amber'], [`${TREND_ARROW[g.trend]} ${g.trend.toLowerCase()}`, 'neutral']],
      dot: GAUGE_COLORS[g.severity],
      rows: [['Flow now', `${fmt(g.current_discharge_cms)} m³/s (${g.ratio_to_normal ?? '—'}× normal)`],
        ['7-day peak', `${fmt(g.forecast_peak_cms)} m³/s → ${GAUGE_LABEL[g.forecast_severity].toLowerCase()}`],
        ['Warning / danger', `${fmt(g.warning_level_cms)} / ${fmt(g.danger_level_cms)} m³/s`]],
      hint: 'Click for the 7-day chart',
    }
  }
  if (layer === 'track-points') {
    return { kind: 'CYCLONE TRACK', title: props.grade || 'Low pressure', tone: 'violet', rows: [['Wind', `${props.wind_kmh} km/h`], ['Time', fmtIST(props.at)]] }
  }
  if (layer === 'cells') {
    return { kind: 'AREA SEVERITY', title: props.name, tone: 'amber', rows: [['Level', `${props.level} (${Math.round(props.score * 100)}%)`]] }
  }
  return null
}

export function HoverCard({ hover }) {
  if (!hover?.info) return null
  const { x, y, w, h, info, key } = hover
  const left = x + 18 + 300 > w ? x - 18 - 300 : x + 18
  // Near the bottom edge the card moves up (cards are at most ~260 px tall) instead of being clipped.
  const top = Math.max(8, Math.min(y - 20, h - 268))
  return (
    <>
      {hover.ring && <div className={`hover-ring tone-${info.tone}`} style={{ left: hover.ring[0], top: hover.ring[1] }} />}
      <div key={key} className={`hover-card tone-edge-${info.tone}`} style={{ left, top, maxHeight: h - top - 8 }}>
        <div className="hc-kind">{info.dot && <i style={{ background: info.dot }} />}{info.kind}</div>
        <div className="hc-title">{info.title}</div>
        {info.badges?.filter(Boolean).length > 0 && (
          <div className="hc-badges">{info.badges.filter(Boolean).map(([t, tone]) => <span key={t} className={`badge tone-${tone}`}>{t}</span>)}</div>
        )}
        {info.bar && (
          <div className="hc-bar">
            <div className="bar"><div className={`bar-fill tone-${info.tone === 'red' ? 'red' : info.tone === 'amber' ? 'amber' : 'blue'}`}
                                       style={{ width: `${Math.min(info.bar.value || 0, 1) * 100}%` }} /></div>
            <span>{info.bar.label}</span>
          </div>
        )}
        <dl className="hc-rows">
          {info.rows.filter(Boolean).map(([k, v], i) => (
            <div key={`${k}${i}`}><dt>{k}</dt><dd>{v}</dd></div>
          ))}
        </dl>
        {info.hint && <div className="hc-hint">{info.hint}</div>}
      </div>
    </>
  )
}

