// The rescue workflow on the dashboard (docs/RESCUE_WORKFLOW.md): task lifecycle controls, live
// threads (citizen <-> team <-> command center), the task timeline, and the rescue teams.
import { useEffect, useRef, useState } from 'react'
import { api, timeIST } from './api'
import { Badge, ConfirmButton, Empty, ErrorLine, Icon, Section, useAction } from './ui'

export const TASK_STATUS = {
  open: ['Waiting for a team', 'red'],
  assigned: ['Team assigned', 'violet'],
  en_route: ['Team on the way', 'blue'],
  on_scene: ['Team on scene', 'blue'],
  searching: ['Searching: asked "can you see the team?"', 'amber'],
  awaiting_confirm: ['Rescued? waiting for the person', 'amber'],
  closed: ['Rescue complete', 'green'],
  dismissed: ['Dismissed by the team', 'neutral'],
  cancelled: ['Cancelled by the person', 'neutral'],
  done: ['Rescued', 'green'],
  false_alarm: ['False alarm', 'neutral'],
}
export const ACTIVE = new Set(['open', 'assigned', 'en_route', 'on_scene', 'searching', 'awaiting_confirm'])
const REASON = {
  cant_see_team: 'cannot see any team', wrong_place: 'the team went to the wrong place', stuck_water: 'stuck in deep water',
  stuck_roof: 'stuck on a roof', trapped_inside: 'trapped inside', others_need_help: 'others here still need help',
  medical: 'medical emergency', other: 'other',
}
const REPLY = {
  rescued_yes: ['Confirmed: rescued', 'green'], rescued_no: ['Says NOT rescued', 'red'], see_team_yes: ['Is safe', 'green'],
  see_team_no: ['Cannot see the team', 'red'], cancel_sos: ['Cancelled the request', 'neutral'],
}
const EVENT = {
  assign: 'Team assigned', reassign: 'Team changed', unassign: 'Team removed', accept: 'Team accepted', en_route: 'Team on the way',
  on_scene: 'Team on scene', rescued: 'Team: rescued', not_found: 'Team: nobody found, person asked', dismiss: 'Team dismissed the SOS',
  cant_reach: 'Team cannot reach', rescued_yes: 'Person: YES, rescued', rescued_no: 'Person: NOT rescued',
  see_team_yes: 'Person: safe', see_team_no: 'Person: cannot see the team', cancel_sos: 'Person cancelled', checked_in: 'Checked in at a shelter',
  reopened: 'Reopened: phone heard again', resolved: 'Closed: nobody flagged any more',
}
const TEAM_STATUS = { available: ['Available', 'green'], busy: ['On a task', 'violet'], off_duty: ['Off duty', 'neutral'],
  backup: ['Needs backup', 'amber'], sos: ['TEAM SOS', 'red'] }
const KIND_ICON = { boat: 'route', vehicle: 'route', foot: 'users', medical: 'plus', supply: 'shelter' }

export function StatusChip({ t }) {
  const [label, tone] = TASK_STATUS[t.status] || [t.status, 'neutral']
  return <Badge tone={tone}>{label}</Badge>
}

function useCountdown(deadline) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    if (!deadline) return undefined
    const i = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(i)
  }, [deadline])
  if (!deadline) return null
  return Math.max(0, Math.round((new Date(deadline).getTime() - now) / 1000))
}

/** What the person said, the question waiting, and the controls for the task's stage. */
export function TaskLifecycle({ t, teams, shelters, refresh, compact = false }) {
  const { busy, error, run } = useAction(refresh)
  const [teamId, setTeamId] = useState('')
  const [rescued, setRescued] = useState(null)        // {count, place}
  const [why, setWhy] = useState('')
  const left = useCountdown(t.question === 'see_team' ? t.question_deadline : null)
  const act = (body) => run(() => api('POST', `/api/ops/rescue-tasks/${t.id}/act`, body))
  const free = (teams || []).filter((x) => x.status !== 'off_duty' && x.status !== 'sos')
  const active = ACTIVE.has(t.status)
  return (
    <div className="lifecycle">
      <div className="row" style={{ flexWrap: 'wrap' }}>
        <StatusChip t={t} />
        {t.team_info && <span className="small"><Icon name={KIND_ICON[t.team_info.kind] || 'users'} size={12} /> <b>{t.team_info.name}</b></span>}
        {t.reopened > 0 && <Badge tone="red">REOPENED</Badge>}
        {t.messages > 0 && <span className="muted small"><Icon name="sms" size={12} /> {t.messages}</span>}
      </div>
      {t.reply && (
        <div className={REPLY[t.reply.kind]?.[1] === 'red' ? 'warn-line' : 'route-line'}>
          <span><b>{REPLY[t.reply.kind]?.[0] || t.reply.kind}</b>{t.reply.reason ? `: ${REASON[t.reply.reason] || t.reply.reason}` : ''}
            {t.reply.people_left ? ` · ${t.reply.people_left} people still there` : ''} · {timeIST(t.reply.at)}</span>
        </div>
      )}
      {t.status === 'searching' && left !== null && (
        <p className="small" style={{ margin: 0 }}>
          {left > 0 ? <>Waiting for the person's reply: <b className="num">{Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')}</b> before the team may dismiss.</>
            : t.dismiss_allowed ? <>No reply in 10 minutes: the team may dismiss.</> : <>The person replied: the team keeps searching.</>}
        </p>
      )}
      {t.status === 'awaiting_confirm' && <p className="small muted" style={{ margin: 0 }}>Closes when the person taps YES (or SMS YES), or checks in at a shelter.</p>}
      {t.status === 'dismissed' && t.dismiss_reason && <p className="small muted" style={{ margin: 0 }}>Reason: {t.dismiss_reason}</p>}
      {active && !compact && (
        <>
          <div className="row">
            <select className="input" value={teamId} onChange={(e) => setTeamId(e.target.value)}>
              <option value="">{t.team_id ? 'Change team…' : 'Choose a team…'}</option>
              {free.map((x) => <option key={x.id} value={x.id}>{x.name} · {x.kind} · {TEAM_STATUS[x.status]?.[0] || x.status}</option>)}
            </select>
            <button className="btn primary sm" disabled={busy || !teamId} onClick={() => act({ team_id: Number(teamId) }).then(() => setTeamId(''))}>
              {t.team_id ? 'Reassign' : 'Assign'}
            </button>
          </div>
          {t.team_id && (
            <>
              <div className="muted small">Acting for the team (radio report): same rules as the team app</div>
              <div className="row" style={{ flexWrap: 'wrap' }}>
                {t.status === 'assigned' && <button className="btn sm" disabled={busy} onClick={() => act({ action: 'en_route' })}>On the way</button>}
                {['assigned', 'en_route', 'searching'].includes(t.status) && <button className="btn sm" disabled={busy} onClick={() => act({ action: 'on_scene' })}>On scene</button>}
                {['assigned', 'en_route', 'on_scene', 'searching'].includes(t.status) && (
                  <button className="btn sm green-soft" disabled={busy} onClick={() => setRescued(rescued ? null : { count: t.people.length, place: '' })}>
                    <Icon name="check" size={13} /> Rescued…</button>
                )}
                {['assigned', 'en_route', 'on_scene'].includes(t.status) && <button className="btn sm" disabled={busy} onClick={() => act({ action: 'not_found' })}>Not found</button>}
                {['assigned', 'en_route'].includes(t.status) && <button className="btn sm" disabled={busy} onClick={() => act({ action: 'cant_reach', reason: why || 'reported by radio' })}>Can't reach</button>}
                {t.status === 'searching' && (
                  <ConfirmButton className="btn sm danger-soft" disabled={busy || !t.dismiss_allowed} confirmLabel="Confirm dismiss"
                                 title={t.dismiss_allowed ? 'No reply in 10 minutes' : 'Allowed only after 10 minutes with no reply'}
                                 onConfirm={() => act({ action: 'dismiss', reason: why || 'nobody at the location, phone not answering' })}>Dismiss SOS</ConfirmButton>
                )}
              </div>
              {(t.status === 'searching' || ['assigned', 'en_route'].includes(t.status)) && (
                <input className="input" value={why} placeholder="Reason (for can't reach / dismiss)" onChange={(e) => setWhy(e.target.value)} />
              )}
              {rescued && (
                <div className="row">
                  <input className="input num" style={{ width: 70 }} type="number" min="1" value={rescued.count} onChange={(e) => setRescued({ ...rescued, count: e.target.value })} />
                  <select className="input" value={rescued.place} onChange={(e) => setRescued({ ...rescued, place: e.target.value })}>
                    <option value="">Taken to… (optional)</option>
                    {(shelters || []).filter((s) => s.status === 'open').map((s) => <option key={s.id} value={s.id}>{s.name.replace(/^DEMO /, '')}</option>)}
                  </select>
                  <button className="btn primary sm" disabled={busy} onClick={() => act({ action: 'rescued', count: Number(rescued.count) || 0, place_id: rescued.place ? Number(rescued.place) : null }).then(() => setRescued(null))}>Save</button>
                </div>
              )}
            </>
          )}
        </>
      )}
      <ErrorLine error={error} />
    </div>
  )
}

/** One thread: a task's (citizen <-> team <-> command center) or a team's channel. Live while open. */
export function Thread({ taskId, teamId, tick }) {
  const path = taskId ? `/api/ops/rescue-tasks/${taskId}/messages` : `/api/teams/${teamId}/messages`
  const [msgs, setMsgs] = useState([])
  const [text, setText] = useState('')
  const { busy, error, run } = useAction()
  const box = useRef(null)
  const load = () => api('GET', path).then(setMsgs).catch(() => {})
  useEffect(() => {
    load()
    const i = setInterval(load, 4000)
    return () => clearInterval(i)
  }, [path, tick]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight }, [msgs.length])
  const send = (t) => run(async () => { await api('POST', path, { text: t }); setText(''); load() })
  const quick = taskId ? ['Help is coming, stay where you are', 'Move to the highest floor or roof', 'Keep your phone on, we are tracking you']
    : ['Go to the next task', 'Return to base', 'Backup is on the way']
  return (
    <div className="thread">
      <div className="thread-list" ref={box}>
        {msgs.length === 0 && <p className="muted small" style={{ margin: 0 }}>No messages yet.</p>}
        {msgs.map((x) => (
          <div key={x.id} className={`msg from-${x.from}`}>
            <div className="msg-head"><b>{x.name || x.from}</b><span>{timeIST(x.at)}{x.via === 'sms' ? ' · SMS' : ''}</span></div>
            <div>{x.text}</div>
          </div>
        ))}
      </div>
      <div className="chips">{quick.map((q) => <button key={q} className="chip" disabled={busy} onClick={() => send(q)}>{q}</button>)}</div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (text.trim()) send(text.trim()) }}>
        <input className="input" value={text} maxLength={400} placeholder={taskId ? 'Message the person and the team' : 'Message the team'} onChange={(e) => setText(e.target.value)} />
        <button className="btn primary sm" disabled={busy || !text.trim()}>Send</button>
      </form>
      <ErrorLine error={error} />
    </div>
  )
}

export function Timeline({ taskId, tick }) {
  const [ev, setEv] = useState([])
  useEffect(() => { api('GET', `/api/ops/rescue-tasks/${taskId}/events`).then(setEv).catch(() => {}) }, [taskId, tick])
  if (!ev.length) return <p className="muted small" style={{ margin: 0 }}>No changes yet.</p>
  return (
    <ol className="timeline">
      {ev.map((e) => (
        <li key={e.id} className={e.kind.startsWith('refused') ? 'refused' : ''}>
          <span className="num">{timeIST(e.at)}</span>
          <span><b>{e.kind.startsWith('refused') ? `Refused (${e.kind.slice(8)})` : EVENT[e.kind] || e.kind}</b>
            {' '}<span className="muted">{e.actor}{e.data?.member ? ` · ${e.data.member}` : ''}{e.data?.team ? ` · ${e.data.team}` : ''}
              {e.data?.reason ? ` · ${REASON[e.data.reason] || e.data.reason}` : ''}{e.data?.count ? ` · ${e.data.count} people` : ''}
              {e.data?.error ? ` · ${e.data.error}` : ''}{e.data?.via === 'sms' ? ' · by SMS' : ''}</span></span>
        </li>
      ))}
    </ol>
  )
}

/** Rescue teams: create (the code goes into the rescue app), see where they are, talk to them. */
export function TeamsPanel({ teams, refresh, onFly }) {
  const { busy, error, run } = useAction(refresh)
  const [f, setF] = useState({ name: '', kind: 'boat', capacity: 8 })
  const [open, setOpen] = useState(null)              // team id whose channel is open
  const list = teams || []
  const create = () => run(async () => { await api('POST', '/api/teams', { ...f, capacity: Number(f.capacity) || 8 }); setF({ name: '', kind: 'boat', capacity: 8 }) })
  return (
    <Section title={`Rescue teams (${list.length})`} right={<span className="muted small">sign in with the code in the Suraksha Rescue app</span>}>
      <div className="row">
        <input className="input" value={f.name} placeholder="Team name, e.g. NDRF Boat 3" onChange={(e) => setF({ ...f, name: e.target.value })} />
        <select className="input" style={{ width: 92 }} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
          <option value="boat">Boat</option><option value="vehicle">Vehicle</option><option value="foot">On foot</option>
          <option value="medical">Medical</option><option value="supply">Supply</option>
        </select>
        <input className="input num" style={{ width: 56 }} type="number" min="1" title="Capacity (people)" value={f.capacity} onChange={(e) => setF({ ...f, capacity: e.target.value })} />
        <button className="btn primary sm" disabled={busy || f.name.trim().length < 2} onClick={create}>Add</button>
      </div>
      <ErrorLine error={error} />
      {list.length === 0 && <Empty>No teams yet. Add one, then sign in on the team's phone with its code.</Empty>}
      {list.map((x) => {
        const [label, tone] = TEAM_STATUS[x.status] || [x.status, 'neutral']
        const seen = x.last_seen_at ? Math.round((Date.now() - new Date(x.last_seen_at).getTime()) / 60000) : null
        return (
          <div key={x.id} className="card">
            <div className="card-head">
              <div className="grow">
                <div className="card-title">{x.name} <span className="muted small">· {x.kind} · {x.capacity} places</span></div>
                <div className="card-sub">Code <b className="mono">{x.code}</b> · {x.members.length} signed in
                  {seen !== null ? ` · seen ${seen < 1 ? 'just now' : `${seen} min ago`}` : ''}
                  {x.members.some((mm) => mm.via === 'sms') ? ' · on SMS' : ''}</div>
              </div>
              <Badge tone={tone}>{label}</Badge>
            </div>
            <div className="card-actions">
              {x.lat !== null && <button className="btn sm" onClick={() => onFly({ kind: 'point', lat: x.lat, lon: x.lon, zoom: 15 })}><Icon name="locate" size={13} /> Locate</button>}
              <button className="btn sm" onClick={() => setOpen(open === x.id ? null : x.id)}><Icon name="sms" size={13} /> {open === x.id ? 'Hide channel' : 'Channel'}</button>
              {(x.status === 'sos' || x.status === 'backup') && <button className="btn sm" disabled={busy} onClick={() => run(() => api('PATCH', `/api/teams/${x.id}`, { status: x.tasks.length ? 'busy' : 'available' }))}>Clear alert</button>}
              <ConfirmButton className="btn sm" disabled={busy} confirmLabel="New code: signs everyone out" onConfirm={() => run(() => api('POST', `/api/teams/${x.id}/code`))}>New code</ConfirmButton>
              {x.tasks.length === 0 && <ConfirmButton className="btn sm danger-soft" disabled={busy} confirmLabel="Confirm delete" onConfirm={() => run(() => api('DELETE', `/api/teams/${x.id}`))}>Delete</ConfirmButton>}
            </div>
            {open === x.id && <Thread teamId={x.id} />}
          </div>
        )
      })}
    </Section>
  )
}
