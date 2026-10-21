// Zone 2 (bottom): collapsible layer switches that double as the map legend, with live counts.
import { useState } from 'react'
import { C, GAUGE_COLORS, LEVEL_COLORS, PERSON_COLORS } from './api'
import { Icon } from './ui'

const sw = (style, key) => <i key={key} className="sw" style={style} />
const dots = (colors) => <span className="sw-row">{colors.map((c) => sw({ background: c, borderRadius: '50%', width: 7, height: 7 }, c))}</span>
const strips = (colors, h = 10) => <span className="sw-row">{colors.map((c) => sw({ background: c, height: h }, c))}</span>

export default function Legend({ hidden, setHidden, data, isLive }) {
  const [open, setOpen] = useState(() => window.innerHeight >= 900)
  const roads = data.roads || []
  const rows = [
    ['grid', 'Severity grid', 'weather + rivers, 11 km cells', strips(Object.values(LEVEL_COLORS).map((c) => `${c}66`)), data.severity?.cells?.length],
    ['hazards', 'Official flood zones', null, sw({ background: '#EF444455', border: '1.5px solid #B91C1C' }), data.hazards?.length],
    ['shelters', 'Shelters', 'blue open · amber >80% · red full/closed', dots([C.blue, C.amber, C.red]), data.shelters?.length],
    ['tasks', 'Rescue tasks & teams', 'ring size = people · pulsing = SOS waiting · badges = boat / van / medical / supply teams', sw({ border: `2px solid ${C.red}`, borderRadius: '50%', width: 11, height: 11 }), data.tasks?.length],
    ['people', 'Citizen pings', 'red rescue · amber watch · green safe', dots([PERSON_COLORS.RESCUE, PERSON_COLORS.WATCH, PERSON_COLORS.SAFE]), data.people?.length],
    ['facilities', 'Shelter & hospital directory', 'off by default · zoom in: blue-ring hospitals · green official list · teal cyclone shelters · grey candidates',
      dots([C.blue, C.green, C.teal, '#94A3B8']), data.facilities?.length || 0],
    ['routes', 'Evacuation routes', 'roads people were sent along; wider = more people', sw({ background: C.teal, height: 4 }), data.routenet?.features?.length || 0],
    ['roads', 'Road blocks', 'black blocked · blue flooded · amber risky', dots([C.ink, C.blue, C.amber]), roads.length],
    ['risk', 'AI road flood risk', 'dashed = blocked for routing', strips(Object.values(LEVEL_COLORS), 4), data.risk?.corridors?.length],
    ['storm', 'Cyclone track', null, sw({ background: C.violet, height: 3 }), data.storm?.points?.length],
    isLive
      ? ['gauges', 'Live river gauges', 'green normal · amber warning · orange danger · red extreme', dots(Object.values(GAUGE_COLORS)), data.live?.gauges?.length]
      : ['rivers', 'River gauge labels', 'GloFAS flow vs normal', sw({ background: '#fff', border: `1.5px solid ${C.blue}`, borderRadius: 5 }), data.rivers?.rivers?.length],
  ].filter((r) => !isLive || !['grid', 'hazards', 'tasks', 'people', 'storm'].includes(r[0]) || r[4])
  return (
    <div className="float legendcard">
      <button className="legend-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <Icon name="layers" size={14} /><span className="grow">MAP LAYERS</span>
        <Icon name={open ? 'chevronDown' : 'chevronUp'} size={14} />
      </button>
      {open && rows.map(([key, label, sub, swatch, count]) => (
        <label key={key} className="legend-row" title={sub || label}>
          <input type="checkbox" checked={!hidden[key]} onChange={() => setHidden({ ...hidden, [key]: !hidden[key] })} />
          {swatch}
          <span className="lbl">{label}</span>
          <span className="cnt">{count ?? ''}</span>
        </label>
      ))}
    </div>
  )
}
