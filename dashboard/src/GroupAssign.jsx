// Several SOS calls in one locality, one or two teams for all of them
// (POST /api/ops/rescue-tasks/group-suggest | group-assign, routers/rescue.py).
// Used by the Rescue tab (ticked tasks) and by the map tool "Select SOS area" (a circle).
import { useEffect, useState } from 'react'
import { api } from './api'
import { ErrorLine, Icon, useAction } from './ui'

const km = (m) => (m == null ? '' : m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m)} m`)

export default function GroupAssign({ ids, circle, refresh, onClear, onDone, compact }) {
  const [s, setS] = useState(null)
  const [pick, setPick] = useState([])
  const [done, setDone] = useState(null)
  const { busy, error, run } = useAction(refresh)
  const key = circle ? circle.map((x) => x.toFixed(5)).join(',') : (ids || []).join(',')

  useEffect(() => {
    if (!key) { setS(null); return }
    let on = true
    const t = setTimeout(() => {
      api('POST', '/api/ops/rescue-tasks/group-suggest', circle ? { circle } : { task_ids: ids })
        .then((x) => { if (on) { setS(x); setPick((p) => p.filter((id) => x.teams.some((tm) => tm.team_id === id))) } })
        .catch((e) => on && setS({ error: e.message }))
    }, 250)
    return () => { on = false; clearTimeout(t) }
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!key) return null
  const flip = (id) => setPick((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id].slice(-2)))
  const assign = () => run(async () => {
    const r = await api('POST', '/api/ops/rescue-tasks/group-assign', { ...(circle ? { circle } : { task_ids: ids }), team_ids: pick })
    const text = `Assigned · ${Object.entries(r.per_team).map(([n, c]) => `${n}: ${c} task${c === 1 ? '' : 's'}`).join(' · ')}${r.errors.length ? ` · ${r.errors.length} not assigned (${r.errors[0].error})` : ''}`
    setPick([])
    if (onDone) onDone(text)
    else { setDone(text); setS((v) => ({ ...v })) }
  })
  const tasks = s?.tasks || []
  return (
    <div className={`group-assign ${compact ? 'compact' : ''}`}>
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <b className="small">
          {s ? `${tasks.length} task${tasks.length === 1 ? '' : 's'} · ${s.people} people` : 'Looking…'}
          {s?.flooded && <span className="tag amber" style={{ marginLeft: 6 }}>flooded: boats</span>}
          {s?.medical && <span className="tag red" style={{ marginLeft: 6 }}>medical</span>}
        </b>
        {onClear && <button className="btn sm" onClick={onClear}>Clear</button>}
      </div>
      {s?.error && <p className="small" style={{ color: 'var(--red)', margin: 0 }}>{s.error}</p>}
      {s && tasks.length === 0 && !s.error && <p className="muted small" style={{ margin: 0 }}>No task waiting for a team here.</p>}
      {tasks.length > 0 && (
        <>
          <div className="insp-kind">PICK ONE TEAM FOR ALL, OR TWO TO SPLIT BY DISTANCE</div>
          <div className="ga-teams">
            {s.teams.map((tm) => (
              <button key={tm.team_id} className={`ga-team ${pick.includes(tm.team_id) ? 'on' : ''} ${tm.ok ? '' : 'warn'}`}
                      onClick={() => flip(tm.team_id)} title={(tm.reasons || []).join(' · ')}>
                <span className="ga-check">{pick.includes(tm.team_id) ? <Icon name="check" size={12} /> : null}</span>
                <span className="grow">
                  <b>{tm.team}</b> <span className="muted small">{tm.kind}</span>
                  <span className="small muted" style={{ display: 'block' }}>
                    ETA {tm.eta_min} min · {km(tm.distance_m)}{tm.free_in_min ? ` · free in ${tm.free_in_min} min` : ''}{tm.trips > 1 ? ` · ${tm.trips} trips` : ''}
                  </span>
                </span>
              </button>
            ))}
          </div>
          <button className="btn primary wide" disabled={busy || pick.length === 0} onClick={assign}>
            <Icon name="send" size={13} /> {pick.length === 2 ? `Split ${tasks.length} tasks between 2 teams` : `Assign all ${tasks.length} to ${s.teams.find((x) => x.team_id === pick[0])?.team || 'a team'}`}
          </button>
        </>
      )}
      {done && <p className="small" style={{ margin: 0, color: 'var(--green)' }}><Icon name="check" size={12} /> {done}</p>}
      <ErrorLine error={error} />
    </div>
  )
}
