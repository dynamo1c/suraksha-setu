// Map legend that doubles as layer switches.
import { LEVEL_COLORS, PERSON_COLORS } from './api'

const swatch = (style, key) => <i key={key} className="sw" style={style} />
const ROWS = [
  ['grid', 'Severity grid', <span className="sw-row">{Object.values(LEVEL_COLORS).map((c) => swatch({ background: c, opacity: 0.6 }, c))}</span>],
  ['hazards', 'Flood zones (official)', swatch({ background: '#b5172b', opacity: 0.5 })],
  ['shelters', 'Shelters (blue → red = filling up)', swatch({ background: '#1e88e5', borderRadius: '50%' })],
  ['tasks', 'Rescue tasks (size = people)', swatch({ border: '2px solid #d7263d', borderRadius: '50%' })],
  ['people', 'People (red rescue, orange watch, green safe)',
    <span className="sw-row">{['RESCUE', 'WATCH', 'OK', 'SAFE'].map((s) => swatch({ background: PERSON_COLORS[s], borderRadius: '50%', width: 7, height: 7 }, s))}</span>],
  ['roads', 'Roads: black blocked, blue flooded, yellow risky', swatch({ background: '#1565c0' })],
  ['risk', 'AI road flood risk (dashed = blocked)',
    <span className="sw-row">{Object.values(LEVEL_COLORS).map((c) => swatch({ background: c, height: 4 }, c))}</span>],
  ['storm', 'Cyclone track', swatch({ background: '#5b2a86', height: 3 })],
]

export default function Legend({ hidden, setHidden }) {
  return (
    <div className="legend-box">
      {ROWS.map(([key, label, sw]) => (
        <label key={key}>
          <input type="checkbox" checked={!hidden[key]} onChange={() => setHidden({ ...hidden, [key]: !hidden[key] })} />
          {sw}
          <span>{label}</span>
        </label>
      ))}
    </div>
  )
}
