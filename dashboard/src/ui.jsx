// Shared UI pieces: line icons, cards, badges, bars and the async-action hook.
import { useEffect, useState } from 'react'
import { LEVEL_COLORS } from './api'

// Minimal 24-unit stroke icons (drawn at 16-18 px).
const PATHS = {
  inspect: 'M4 3l6.5 17 2.4-7.1 7.1-2.4z',
  block: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM5.6 5.6l12.8 12.8',
  shelter: 'M3 10.5 12 3l9 7.5M5 9.5V21h14V9.5M10 21v-6h4v6',
  hazard: 'M12 3l8.5 6.2-3.2 10.8H6.7L3.5 9.2z',
  route: 'M6 21a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM18 7a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM8 19h7.5a3.5 3.5 0 0 0 0-7h-7a3.5 3.5 0 0 1 0-7H16',
  lock: 'M6 11h12v10H6zM8.5 11V7.5a3.5 3.5 0 0 1 7 0V11',
  unlock: 'M6 11h12v10H6zM8.5 11V7.5a3.5 3.5 0 0 1 6.8-1.2',
  locate: 'M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 1v4M12 19v4M1 12h4M19 12h4M12 10a2 2 0 1 0 0 4 2 2 0 0 0 0-4z',
  close: 'M6 6l12 12M18 6 6 18',
  layers: 'M12 3l9 5-9 5-9-5zM3 13l9 5 9-5',
  chevronDown: 'M6 9l6 6 6-6',
  chevronUp: 'M6 15l6-6 6 6',
  alert: 'M12 3 2 21h20zM12 10v5M12 18h.01',
  phone: 'M5 3h4l2 5-2.5 1.5a11 11 0 0 0 6 6L16 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 5a2 2 0 0 1 2-2z',
  message: 'M21 15a2 2 0 0 1-2 2H8l-5 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z',
  sensor: 'M2 13c2-2 4-2 6 0s4 2 6 0 4-2 6 0M2 19c2-2 4-2 6 0s4 2 6 0 4-2 6 0M12 3v6M9 6h6',
  wind: 'M3 8h10a3 3 0 1 0-3-3M3 12h15a3 3 0 1 1-3 3M3 16h7',
  rain: 'M7 15a4.5 4.5 0 1 1 1-8.9A6 6 0 0 1 19.5 9 3.5 3.5 0 0 1 18 15zM8 18l-1 3M12 18l-1 3M16 18l-1 3',
  river: 'M12 3s6 6.6 6 11a6 6 0 0 1-12 0c0-4.4 6-11 6-11z',
  users: 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 7M18 14.5a6 6 0 0 1 3.5 5.5',
  check: 'M5 12.5l4.5 4.5L19 7',
  send: 'M21 3 10 14M21 3l-7 18-4-7-7-4z',
  refresh: 'M20 12a8 8 0 1 1-2.4-5.7L20 8.5M20 3v5.5h-5.5',
  search: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4',
  fit: 'M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5',
  clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3.5 2',
  plus: 'M12 5v14M5 12h14',
  shield: 'M12 3l8 3v6c0 5-3.5 8.2-8 9-4.5-.8-8-4-8-9V6z',
  flag: 'M5 21V4M5 4h12l-2.5 4L17 12H5',
  pencil: 'M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4',
  gauge: 'M12 14l4-4M4.5 18a9 9 0 1 1 15 0',
  activity: 'M3 12h4l3-8 4 16 3-8h4',
  sms: 'M4 5h16v11H8l-4 4z',
  target: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z',
}

export function Icon({ name, size = 16, className = '', title }) {
  return (
    <svg className={`icon ${className}`} width={size} height={size} viewBox="0 0 24 24" fill="none"
         stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"
         aria-hidden={title ? undefined : true} role={title ? 'img' : undefined}>
      {title && <title>{title}</title>}
      <path d={PATHS[name] || PATHS.alert} />
    </svg>
  )
}

/** Titled section inside the dock. */
export function Section({ title, right, children, className = '' }) {
  return (
    <section className={`section ${className}`}>
      {(title || right) && (
        <header className="section-head">
          <h3>{title}</h3>
          {right && <div className="section-right">{right}</div>}
        </header>
      )}
      {children}
    </section>
  )
}

export function Level({ level, score }) {
  return (
    <span className={`badge level-${(level || 'LOW').toLowerCase()}`}>
      {score !== undefined && <b className="num">{Math.round(score * 100)}%</b>}
      {level}
    </span>
  )
}

/** Small coloured status badge. tone: neutral | blue | green | amber | red. */
export function Badge({ tone = 'neutral', children, className = '' }) {
  return <span className={`badge tone-${tone} ${className}`}>{children}</span>
}

/** Horizontal progress bar; value 0..1. */
export function Bar({ value, tone = 'blue', marker }) {
  const pct = Math.max(0, Math.min(value || 0, 1)) * 100
  return (
    <div className="bar">
      <div className={`bar-fill tone-${tone}`} style={{ width: `${pct}%` }} />
      {marker !== undefined && <div className="bar-marker" style={{ left: `${Math.min(marker, 1) * 100}%` }} />}
    </div>
  )
}

export const levelColor = (level) => LEVEL_COLORS[level] || '#94A3B8'

/** Runs an async action, shows "working" while it runs and the error if it fails. */
export function useAction(onDone) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const run = async (fn) => {
    setBusy(true)
    setError(null)
    try {
      const r = await fn()
      onDone?.(r)
      return r
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, run }
}

/**
 * A button that asks "are you sure?" in place: the first tap arms it (label turns into the
 * question for 4 s), the second tap runs it. Used instead of window.confirm, which some
 * embedded browsers (the Claude browser pane, kiosk webviews) silently answer "no".
 */
export function ConfirmButton({ className = 'btn sm', disabled, onConfirm, confirmLabel = 'Tap again to confirm', title, children }) {
  const [armed, setArmed] = useState(false)
  useEffect(() => {
    if (!armed) return undefined
    const t = setTimeout(() => setArmed(false), 4000)
    return () => clearTimeout(t)
  }, [armed])
  return (
    <button className={`${className}${armed ? ' armed' : ''}`} disabled={disabled} title={title}
            onClick={() => { if (armed) { setArmed(false); onConfirm() } else setArmed(true) }}>
      {armed ? confirmLabel : children}
    </button>
  )
}

export function ErrorLine({ error }) {
  return error ? <p className="error-line"><Icon name="alert" size={14} /> {error}</p> : null
}

export function Empty({ children }) {
  return <p className="empty">{children}</p>
}
