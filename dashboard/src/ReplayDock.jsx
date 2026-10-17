// Zone 3: the replay clock as a floating timeline dock with Cyclone Michaung story chapters.
import { api, fmtIST, istToUtcIso } from './api'
import { ErrorLine, Icon, useAction } from './ui'

const SPEEDS = [[1, 'real time'], [60, '1 min = 1 h'], [360, '10 s = 1 h'], [1800, '2 s = 1 h']]

export default function ReplayDock({ clock, onChange, chapters = [], title }) {
  const CHAPTERS = chapters
  const { busy, error, run } = useAction(onChange)
  const now = clock?.now ? new Date(clock.now).getTime() : null
  const setAt = (local) => run(() => api('POST', '/api/ops/clock', { at: istToUtcIso(local), speed: clock?.speed || 1 }))
  const setSpeed = (speed) => run(() => api('POST', '/api/ops/clock', { at: clock.now, speed }))
  // The chapter we are in = the last one that has started.
  const starts = CHAPTERS.map(([local]) => new Date(istToUtcIso(local)).getTime())
  const current = now === null ? -1 : starts.reduce((acc, t, i) => (now >= t ? i : acc), -1)

  return (
    <div className="float replay" aria-label="Replay clock">
      <div className="replay-top">
        <span className={`badge ${clock?.simulated ? 'tone-violet' : 'tone-green'}`}><Icon name="clock" size={12} />{clock?.simulated ? 'REPLAY' : 'LIVE'}</span>
        <span className="replay-time">{fmtIST(clock?.now)}</span>
        <div className="speeds" role="group" aria-label="Replay speed">
          {SPEEDS.map(([s, label]) => (
            <button key={s} disabled={busy || !clock} className={clock?.speed === s ? 'on' : ''} title={label} onClick={() => setSpeed(s)}>{s}×</button>
          ))}
        </div>
        {title && <span className="small muted replay-title">{title}</span>}
      </div>
      <div className="chapters">
        {CHAPTERS.map(([local, when, what], i) => (
          <button key={local} disabled={busy} className={`chapter ${i === current ? 'on' : i < current ? 'past' : ''}`} onClick={() => setAt(local)}>
            <i /><b>{when}</b> {what}
          </button>
        ))}
      </div>
      <ErrorLine error={error} />
    </div>
  )
}
