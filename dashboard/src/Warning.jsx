// The warning stage (services/warning.py): before anything is declared, the forecast's alert and the
// boundary the system recommends. "Review boundary" loads it into the declare tool, where the official
// can drag corners, then picks shelters (official ones start ON) and declares.
import { useEffect, useState } from 'react'
import { api } from './api'
import { Icon } from './ui'

const ist = (t) => new Date(t).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' })

export function useWarning(tick) {
  const [w, setW] = useState(null)
  useEffect(() => {
    let on = true
    const load = () => api('GET', '/api/ops/warning').then((x) => on && setW(x)).catch(() => {})
    load()
    const id = setInterval(load, 20000)
    return () => { on = false; clearInterval(id) }
  }, [tick])
  return w?.active ? w : null
}

export default function WarningCard({ w, onReview, onFly }) {
  const [small, setSmall] = useState(false)
  if (!w) return null
  const rec = w.recommendation
  const ringBounds = () => {
    const la = rec.ring.map((p) => p[0]), lo = rec.ring.map((p) => p[1])
    return [[Math.min(...lo), Math.min(...la)], [Math.max(...lo), Math.max(...la)]]
  }
  if (small) {
    return (
      <button className={`warn-pill ${w.level.toLowerCase()}`} onClick={() => setSmall(false)}>
        <span className="pulse" /> {w.title}
      </button>
    )
  }
  return (
    <div className={`warn-card ${w.level.toLowerCase()}`} role="alert">
      <div className="warn-top">
        <span className="pulse" />
        <div className="grow">
          <div className="warn-title">{w.title}</div>
          <div className="warn-src">{w.source}</div>
        </div>
        <button className="icon-btn" title="Minimise" onClick={() => setSmall(true)}><Icon name="close" size={14} /></button>
      </div>
      <ul className="warn-lines">{w.lines.map((l) => <li key={l}>{l}</li>)}</ul>
      <div className="warn-rec">
        <div className="warn-rec-head">RECOMMENDED EMERGENCY BOUNDARY</div>
        <div className="warn-stats">
          <div><b>{rec.area_km2}</b><span>km²</span></div>
          <div><b>{rec.people}</b><span>people</span></div>
          <div><b>{rec.shelters}</b><span>official shelters</span></div>
          {rec.impact_at && <div><b>{ist(rec.impact_at)}</b><span>danger from (IST)</span></div>}
        </div>
        <p className="small muted" style={{ margin: 0 }}>
          Drawn from the next 36 h forecast: places that reach HIGH risk where people live. You can move every corner before declaring.
        </p>
      </div>
      <div className="row">
        <button className="btn primary" onClick={() => { onFly({ kind: 'bounds', bounds: ringBounds() }); onReview(rec.ring, w) }}>
          <Icon name="hazard" size={14} /> Review boundary &amp; declare
        </button>
        {w.storm && <button className="btn sm" onClick={() => onFly({ kind: 'storm' })}>Show storm track</button>}
      </div>
    </div>
  )
}
