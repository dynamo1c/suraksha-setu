// Small shared UI pieces.
import { useState } from 'react'
import { LEVEL_COLORS } from './api'

export function Panel({ title, children, right, className = '' }) {
  return (
    <section className={`panel ${className}`}>
      <h2>
        {title}
        {right && <span className="panel-right">{right}</span>}
      </h2>
      {children}
    </section>
  )
}

export function Level({ level }) {
  return <span className="level" style={{ background: LEVEL_COLORS[level] || '#999' }}>{level}</span>
}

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

export function ErrorLine({ error }) {
  return error ? <p className="danger small">{error}</p> : null
}
