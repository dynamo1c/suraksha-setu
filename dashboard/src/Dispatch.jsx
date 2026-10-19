// Dispatch help (core/dispatch.py on the server): which team for which task, waiting clocks,
// response-time numbers. Officials always decide: nothing is assigned until a button is pressed.
import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { Badge, ErrorLine, Icon, Section, useAction } from './ui'

const KIND = { boat: 'Boat', vehicle: 'Vehicle', foot: 'On foot', medical: 'Medical', supply: 'Supply' }

/** How long a task has waited: green < 15 min, amber < 30, red after (waiting for a team);
 *  a task with a team but no update for 10+ min shows "no update" in amber. */
export function WaitChip({ t }) {
  if (t.waited_min === null || t.waited_min === undefined) return null
  const open = t.status === 'open'
  const final = ['closed', 'dismissed', 'cancelled', 'done', 'false_alarm'].includes(t.status)
  if (final) return null
  if (!open) {
    const quiet = t.since_update_min ?? 0
    if (quiet < 10) return null
    return <span className={`wait ${quiet >= 20 ? 'red' : 'amber'}`} title="Time since the team's last update">
      <Icon name="clock" size={11} /> no update {fmtMin(quiet)}</span>
  }
  const tone = t.waited_min >= 30 ? 'red' : t.waited_min >= 15 ? 'amber' : 'green'
  return <span className={`wait ${tone}`} title="Waiting for a team">
    <Icon name="clock" size={11} /> waiting {fmtMin(t.waited_min)}{t.age_boost >= 1 ? ` · +${Math.round(t.age_boost)}` : ''}</span>
}

export const fmtMin = (m) => (m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}`)

/** The best teams for one task with their reasons, each with Assign. */
export function SuggestBox({ t, refresh }) {
  const [s, setS] = useState(null)
  const { busy, error, run } = useAction(refresh)
  useEffect(() => {
    let live = true
    api('GET', `/api/ops/rescue-tasks/${t.id}/suggest`).then((r) => live && setS(r)).catch(() => live && setS({ teams: [] }))
    return () => { live = false }
  }, [t.id, t.status, t.team_id])
  if (!s) return <p className="muted small" style={{ margin: 0 }}>Finding the best team…</p>
  const usable = s.teams.filter((x) => x.ok)
  return (
    <div className="suggest">
      <div className="row small" style={{ gap: 6 }}>
        <b>Suggested team</b>
        {s.flooded && <Badge tone="blue">flooded area: boats only</Badge>}
        {s.medical && <Badge tone="red">medical need</Badge>}
      </div>
      {s.teams.length === 0 && <p className="muted small" style={{ margin: 0 }}>No team is available (all off duty or in SOS). Create or call in a team below.</p>}
      {s.teams.slice(0, 4).map((x, i) => (
        <div key={x.team_id} className={`suggest-row ${x.ok ? '' : 'unsuitable'} ${i === 0 && x.ok ? 'best' : ''}`}>
          <div className="grow">
            <div><b>{x.team}</b> <span className="muted small">{KIND[x.kind] || x.kind}</span>
              {x.ok && <span className="num small"> · arrives in ~{x.eta_min} min</span>}</div>
            <div className="muted small">{x.reasons.join(' · ')}</div>
          </div>
          {x.ok && t.team_id !== x.team_id && (
            <button className={`btn sm ${i === 0 ? 'primary' : ''}`} disabled={busy}
                    onClick={() => run(() => api('POST', `/api/ops/rescue-tasks/${t.id}/act`, { team_id: x.team_id }))}>
              {t.team_id ? 'Reassign' : 'Assign'}</button>
          )}
          {t.team_id === x.team_id && <Badge tone="green">assigned</Badge>}
        </div>
      ))}
      {usable.length === 0 && s.teams.length > 0 && <p className="small" style={{ margin: 0, color: 'var(--red)' }}>No suitable team: every team listed cannot reach this task.</p>}
      <ErrorLine error={error} />
    </div>
  )
}

/** One plan for every task still waiting: highest priority first. Assign row by row, or all at once. */
export function PlanCard({ tasks, refresh, onPick }) {
  const [plan, setPlan] = useState(null)
  const [open, setOpen] = useState(true)
  const [all, setAll] = useState(false)
  const { busy, error, run } = useAction(refresh)
  const waiting = (tasks || []).filter((t) => t.status === 'open').length
  const teamsKey = useRef('')
  const load = () => api('GET', '/api/ops/dispatch-plan').then(setPlan).catch(() => {})
  useEffect(() => {
    load()
    const i = setInterval(load, 20000)
    return () => clearInterval(i)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  // re-plan when the waiting list changes
  useEffect(() => {
    const k = (tasks || []).filter((t) => t.status === 'open').map((t) => t.id).join(',')
    if (k !== teamsKey.current) { teamsKey.current = k; load() }
  }, [tasks]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!waiting) return null
  const rows = plan?.rows || []
  const assign = (pairs) => run(async () => { await api('POST', '/api/ops/dispatch-plan/apply', { pairs }); await load() })
  return (
    <Section title={`Suggested plan (${rows.length} of ${waiting} waiting)`}
             right={<button className="btn sm" onClick={() => setOpen(!open)}>{open ? 'Hide' : 'Show'}</button>}>
      {open && (
        <>
          {!plan && <p className="muted small">Planning…</p>}
          {plan && rows.length === 0 && <p className="muted small" style={{ margin: 0 }}>No team can take a waiting task right now (none available, or none suitable).</p>}
          {rows.slice(0, all ? 50 : 3).map((r) => (
            <div key={r.task_id} className="suggest-row">
              <div className="grow" style={{ cursor: 'pointer' }} onClick={() => onPick(r.task_id)}>
                <div><b>#{r.task_id}</b> <span className="muted small">{r.people} {r.people === 1 ? 'person' : 'people'} · P {r.priority}</span>
                  {' → '}<b>{r.team}</b> <span className="num small">~{r.eta_min} min</span></div>
                <div className="muted small">{r.reasons.join(' · ')}</div>
              </div>
              <button className="btn sm" disabled={busy} onClick={() => assign([{ task_id: r.task_id, team_id: r.team_id }])}>Assign</button>
            </div>
          ))}
          {rows.length > 3 && <button className="btn sm" onClick={() => setAll(!all)}>{all ? 'Show top 3' : `Show all ${rows.length}`}</button>}
          {rows.length > 1 && (
            <button className="btn primary sm" disabled={busy} onClick={() => assign(rows.map((r) => ({ task_id: r.task_id, team_id: r.team_id })))}>
              <Icon name="users" size={13} /> Assign all {rows.length}</button>
          )}
          {plan?.no_team?.length > 0 && <p className="muted small" style={{ margin: 0 }}>{plan.no_team.length} waiting task(s) have no suitable team yet.</p>}
          <ErrorLine error={error} />
        </>
      )}
    </Section>
  )
}

/** Response numbers for the header: oldest waiting, median time to a team, median time to rescued. */
export function RescueStats({ tick }) {
  const [s, setS] = useState(null)
  useEffect(() => { api('GET', '/api/ops/rescue-stats').then(setS).catch(() => {}) }, [tick])
  if (!s || s.active === undefined) return null
  return (
    <div className="stat-row">
      <div><span className="num">{s.open}</span><small>waiting</small></div>
      <div className={s.oldest_wait_min >= 30 ? 'red' : s.oldest_wait_min >= 15 ? 'amber' : ''}>
        <span className="num">{s.oldest_wait_min === null ? '-' : fmtMin(s.oldest_wait_min).replace(' h ', 'h')}</span><small>oldest wait</small></div>
      <div><span className="num">{s.median_to_team_min ?? '-'}{s.median_to_team_min !== null ? ' min' : ''}</span><small>to a team (median)</small></div>
      <div><span className="num">{s.median_to_rescue_min ?? '-'}{s.median_to_rescue_min !== null ? ' min' : ''}</span><small>to rescued (median)</small></div>
      <div><span className="num">{s.closed}</span><small>rescued</small></div>
    </div>
  )
}

/** A short beep when a task waiting for a team turns red (30 min), once per task. */
export function useRedAlert(tasks) {
  const seen = useRef(new Set())
  const first = useRef(true)
  useEffect(() => {
    const red = (tasks || []).filter((t) => t.status === 'open' && t.waited_min >= 30).map((t) => t.id)
    const fresh = red.filter((id) => !seen.current.has(id))
    red.forEach((id) => seen.current.add(id))
    if (first.current) { first.current = false; return }      // no beep for the ones already red on load
    if (fresh.length) beep()
  }, [tasks])
}

function beep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)()
    const o = ctx.createOscillator(), g = ctx.createGain()
    o.frequency.value = 880; g.gain.value = 0.08
    o.connect(g); g.connect(ctx.destination); o.start(); o.stop(ctx.currentTime + 0.25)
  } catch { /* no audio: the red chip still shows */ }
}
