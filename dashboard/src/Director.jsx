// Demo director (key D): drives the live demo of the past disaster on screen (routers/demo.py) in the
// order of the story. Only the presenter uses it; the audience sees the dashboard react. Nothing here is
// part of the product: it stands in for time passing and for 500 phones in the disaster's area.
import { useEffect, useState } from 'react'
import { api } from './api'
import { ConfirmButton, ErrorLine, Icon, useAction } from './ui'

const ist = (t) => (t ? new Date(t).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' }) : '-')
const ago = (t, now) => {
  if (!t) return 'never'
  const m = Math.round((new Date(now) - new Date(t)) / 60000)
  return m < 1 ? 'just now' : m < 60 ? `${m} min ago` : `${Math.floor(m / 60)} h ${m % 60} min ago`
}

export function useDirectorKey() {
  const [open, setOpen] = useState(() => { try { return localStorage.getItem('suraksha.director') === '1' } catch { return false } })
  useEffect(() => {
    const on = (e) => {
      const tag = (e.target?.tagName || '').toLowerCase()
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || e.target?.isContentEditable) return
      if ((e.key === 'd' || e.key === 'D') && !e.ctrlKey && !e.metaKey && !e.altKey) setOpen((v) => !v)
    }
    window.addEventListener('keydown', on)
    return () => window.removeEventListener('keydown', on)
  }, [])
  useEffect(() => { try { localStorage.setItem('suraksha.director', open ? '1' : '0') } catch { /* private tab */ } }, [open])
  return [open, setOpen]
}

export default function Director({ open, onClose, refresh, locked }) {
  const [s, setS] = useState(null)
  const [msg, setMsg] = useState(null)
  const [wave, setWave] = useState(6)
  const [tick, setTick] = useState(0)
  // Minimized: one line with the clock and the time skips, so the map and the alert card stay visible.
  const [mini, setMini] = useState(() => { try { return localStorage.getItem('suraksha.director.mini') === '1' } catch { return false } })
  const toggleMini = () => setMini((v) => { try { localStorage.setItem('suraksha.director.mini', v ? '0' : '1') } catch { /* private tab */ } return !v })
  const { busy, error, run } = useAction(() => { refresh(); setTick((x) => x + 1) })

  useEffect(() => {
    if (!open || locked) return
    let on = true
    const load = () => api('GET', '/api/demo/status').then((x) => on && setS(x)).catch((e) => on && setS({ error: e.message }))
    load()
    const id = setInterval(load, 3000)
    return () => { on = false; clearInterval(id) }
  }, [open, locked, tick])

  if (!open) return null
  const go = (path, body, label) => run(async () => { const r = await api('POST', path, body); setMsg(label(r)) })
  const replay = Boolean(s?.scenario && s.scenario !== 'live')
  const em = s?.emergency
  const now = s?.clock?.now
  const stage = !replay ? 'Pick a past disaster (top right) to start its demo' : !em ? '1 · Warning: declare from the alert card' : !s.reporting ? '2 · Declared: start the phones'
    : !s.zones ? '3 · Phones reporting: skip time, then mark hazard zones' : !s.teams_sim ? '4 · SOS coming in: start rescue teams' : '5 · Rescue under way'

  return (
    <div className={`director ${mini ? 'mini' : ''}`} role="dialog" aria-label="Demo director">
      <div className="dir-head">
        <Icon name="activity" size={14} />
        <b className="grow">{mini && now ? <span className="mono">{ist(now)} IST</span> : 'Demo director'}</b>
        {!mini && <span className="muted small">key D</span>}
        <button className="icon-btn" title={mini ? 'Show all steps' : 'Minimize'} onClick={toggleMini}>
          <Icon name={mini ? 'chevronDown' : 'chevronUp'} size={14} />
        </button>
        <button className="icon-btn" title="Close (D)" onClick={onClose}><Icon name="close" size={14} /></button>
      </div>
      {locked ? <p className="small muted">Enter the official passcode first.</p> : mini ? (
        <div className="dir-step">
          {[15, 60, 120, 360].map((m) => (
            <button key={m} className="btn sm" disabled={busy || !em}
                    onClick={() => go('/api/demo/skip', { minutes: m }, (r) => `Now ${ist(r.now)} IST`)}>+{m < 60 ? `${m} min` : `${m / 60} h`}</button>
          ))}
          <span className="small muted grow" style={{ textAlign: 'right' }}>{stage.split(' · ')[0]} / 5</span>
          {/* the story's next step, so a minimized director never hides it */}
          {em && !s.reporting ? <button className="btn sm primary" disabled={busy}
            onClick={() => go('/api/demo/start-reporting', undefined, (r) => `${r.households} households reporting`)}>Phones start reporting</button> : null}
          {em && s.reporting && !s.zones ? <button className="btn sm primary" disabled={busy}
            onClick={() => go('/api/demo/zones', undefined, (r) => `${r.added} hazard zones marked`)}>Mark hazard zones</button> : null}
          {em && s.reporting && s.zones && !s.teams_sim ? <button className="btn sm primary" disabled={busy}
            onClick={() => go('/api/demo/teams', undefined, (r) => `${r.teams.length} simulated teams on duty`)}>Start rescue teams</button> : null}
          {em && s.teams_sim > 0 ? <button className="btn sm danger-soft" disabled={busy}
            onClick={() => go('/api/demo/sos-wave', { n: wave }, (r) => `${r.sos} SOS sent now`)}>SOS wave</button> : null}
          {em && s.reporting ? <button className="btn sm" disabled={busy}
            onClick={() => go('/api/demo/sms-burst', undefined, (r) => `${r.sms} SMS on their way`)}>SMS burst</button> : null}
          {msg && <span className="small muted" style={{ flexBasis: '100%' }}>{msg}</span>}
        </div>
      ) : (
        <>
          <div className="dir-clock">
            <span className="mono">{ist(now)} IST</span>
            <span className="small muted">{stage}</span>
          </div>
          {s?.error && <p className="small" style={{ color: 'var(--red)' }}>{s.error}</p>}
          {em && (
            <div className="dir-stats">
              <div><b>{s.heard_now ?? 0}</b><span>phones heard</span></div>
              <div><b>{s.sheltered ?? 0}</b><span>in shelters</span></div>
              <div><b>{s.tasks_open ?? 0}</b><span>waiting</span></div>
              <div><b>{s.tasks_active ?? 0}</b><span>active tasks</span></div>
            </div>
          )}
          {em && s.reporting && <p className="small muted" style={{ margin: 0 }}>
            SMS from simulated phones: {s.sms_in} handled by the gateway path, {s.sms_later} still to come{s.next_sms_at ? ` (next ${ist(s.next_sms_at)} IST)` : ''}
          </p>}
          {em && s.next_sos_at && <p className="small muted" style={{ margin: 0 }}>Next SOS wave at {ist(s.next_sos_at)} IST (+{Math.max(0, Math.round((new Date(s.next_sos_at) - new Date(now)) / 60000))} min)</p>}

          <div className="dir-steps">
            <div className="dir-step">
              <span className="dir-n">0</span>
              <ConfirmButton className="btn sm" disabled={busy} confirmLabel="Confirm: wipe the demo"
                             title={`Back to the warning (${ist(s?.warning_at)} IST): no emergency, 500 registered people at home, official shelters on standby`}
                             onConfirm={() => go('/api/demo/reset', undefined, (r) => `Reset: ${r.people} people in ${r.households} households, ${r.shelters_standby} shelters on standby`)}>
                Reset demo
              </ConfirmButton>
              <span className="small muted">{s?.warning_at ? `${ist(s.warning_at)} IST, warning stage` : 'warning stage'}</span>
            </div>
            <div className={`dir-step ${em ? 'done' : ''}`}>
              <span className="dir-n">1</span>
              <span className="small">Declare from the red alert card (boundary + fixed shelters)</span>
            </div>
            <div className={`dir-step ${s?.reporting ? 'done' : ''}`}>
              <span className="dir-n">2</span>
              <button className="btn sm primary" disabled={busy || !em || s?.reporting}
                      onClick={() => go('/api/demo/start-reporting', undefined, (r) => `${r.households} households reporting · ${r.sos} SOS scheduled · ${r.outside_boundary} outside the boundary send nothing`)}>
                Phones start reporting
              </button>
            </div>
            <div className="dir-step">
              <span className="dir-n">3</span>
              {[60, 120, 360].map((m) => (
                <button key={m} className="btn sm" disabled={busy || !em}
                        onClick={() => go('/api/demo/skip', { minutes: m }, (r) => `Now ${ist(r.now)} IST`)}>+{m / 60} h</button>
              ))}
              <button className="btn sm" disabled={busy || !em} onClick={() => go('/api/demo/skip', { minutes: 15 }, (r) => `Now ${ist(r.now)} IST`)}>+15 min</button>
            </div>
            <div className={`dir-step ${s?.zones ? 'done' : ''}`}>
              <span className="dir-n">4</span>
              <button className="btn sm" disabled={busy || !em}
                      onClick={() => go('/api/demo/zones', undefined, (r) => `${r.added} hazard zones marked`)}>Mark hazard zones</button>
              <span className="small muted">or draw them live with Draw hazard</span>
            </div>
            <div className="dir-step">
              <span className="dir-n">5</span>
              <button className="btn sm danger-soft" disabled={busy || !em} onClick={() => go('/api/demo/sos-wave', { n: wave }, (r) => `${r.sos} SOS sent now`)}>SOS wave now</button>
              <select className="input" style={{ width: 64 }} value={wave} onChange={(e) => setWave(Number(e.target.value))}>
                {[3, 6, 10, 20].map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
              <button className="btn sm" disabled={busy || !em} title="Keypad HELP texts, a SHELTER query and app help packets sent as SMS (no data)"
                      onClick={() => go('/api/demo/sms-burst', undefined, (r) => `${r.sms} SMS on their way through the gateway path`)}>SMS burst</button>
            </div>
            <div className={`dir-step ${s?.teams_sim ? 'done' : ''}`}>
              <span className="dir-n">6</span>
              <button className="btn sm" disabled={busy || !em}
                      onClick={() => go('/api/demo/teams', undefined, (r) => `${r.teams.length} simulated teams on duty (they move by themselves)`)}>Start rescue teams</button>
              <span className="small muted">{s?.teams_sim ? `${s.teams_sim} simulated on duty` : (s?.teams_note || 'boats, fire, ambulance, supply')}</span>
            </div>
          </div>

          <div className="dir-box">
            <div className="row small" style={{ justifyContent: 'space-between' }}>
              <span>Real SMS from the gateway phone: <b style={{ color: s?.sms_paused ? '#FBBF24' : '#34D399' }}>{s?.sms_paused ? 'PAUSED' : 'sending'}</b></span>
              <button className="btn sm" disabled={busy || !s} onClick={() => go('/api/ops/sms-pause', { paused: !s.sms_paused },
                (r) => (r.paused ? 'Real SMS paused: texts wait in the outbox' : 'Real SMS sending again'))}>
                {s?.sms_paused ? 'Resume' : 'Pause'}
              </button>
            </div>
            <span className="small muted">Pause while rehearsing: every declare texts the registered real phones.</span>
          </div>
          {(s?.real_teams || []).length > 0 && (
            <div className="dir-box">
              <div className="insp-kind">REAL RESCUE PHONE{s.team_label ? ` · Demo location: ${s.team_label}` : ''}</div>
              {s.real_teams.map((t) => (
                <div key={t.id} className="row small" style={{ justifyContent: 'space-between' }}>
                  <span>{t.name} · {t.status}</span><span>sign-in code <b className="mono">{t.code}</b></span>
                </div>
              ))}
            </div>
          )}
          {(s?.real_people || []).length > 0 && (
            <div className="dir-box">
              <div className="insp-kind">REAL CITIZEN PHONES{s.victim_label ? ` · Demo location: ${s.victim_label}` : ''}</div>
              {s.real_people.map((p) => (
                <div key={p.id} className="row small" style={{ justifyContent: 'space-between' }}>
                  <span>{p.name}</span>
                  <span>{p.sos ? <b style={{ color: 'var(--red)' }}>SOS · </b> : p.safe ? <b style={{ color: 'var(--green)' }}>SAFE · </b> : null}heard {ago(p.last_at, now)}</span>
                </div>
              ))}
            </div>
          )}
          {msg && <p className="small" style={{ margin: 0 }}><Icon name="check" size={12} /> {msg}</p>}
          <ErrorLine error={error} />
        </>
      )}
    </div>
  )
}
