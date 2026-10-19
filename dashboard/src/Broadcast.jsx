// Broadcast a message (services/broadcast.py): pick who, write (or take a template), see how many
// people it reaches by app and by SMS and what the SMS will cost BEFORE sending.
import { useEffect, useRef, useState } from 'react'
import { api, timeIST } from './api'
import { Badge, ConfirmButton, ErrorLine, Icon, Section, useAction } from './ui'

const TARGETS = [
  ['all', 'Everyone in the emergency'], ['zone', 'One hazard zone'], ['shelter', 'People inside one shelter'],
  ['no_shelter', 'People with no shelter yet'], ['no_contact', 'People not heard from'], ['teams', 'All rescue teams'],
]
const LEVELS = [['info', 'Info'], ['warning', 'Warning'], ['urgent', 'Urgent']]

export function BroadcastPanel({ hazards, shelters }) {
  const [f, setF] = useState({ target: 'all', text: '', level: 'warning', zone_id: '', shelter_id: '' })
  const [pv, setPv] = useState(null)
  const [list, setList] = useState({ templates: [], history: [] })
  const loadList = () => api('GET', '/api/ops/broadcasts').then(setList).catch(() => {})
  const { busy, error, run } = useAction(loadList)
  const timer = useRef(null)
  useEffect(() => { loadList(); const i = setInterval(loadList, 15000); return () => clearInterval(i) }, [])
  const body = () => ({ target: f.target, text: f.text.trim(), level: f.level,
    zone_id: f.target === 'zone' && f.zone_id ? Number(f.zone_id) : null, shelter_id: f.target === 'shelter' && f.shelter_id ? Number(f.shelter_id) : null })
  const ready = f.text.trim() && (f.target !== 'zone' || f.zone_id) && (f.target !== 'shelter' || f.shelter_id)
  useEffect(() => {
    clearTimeout(timer.current)
    if (!ready) { setPv(null); return }
    timer.current = setTimeout(() => api('POST', '/api/ops/broadcasts/preview', body()).then(setPv).catch(() => setPv(null)), 400)
    return () => clearTimeout(timer.current)
  }, [f]) // eslint-disable-line react-hooks/exhaustive-deps
  const open = (shelters || []).filter((s) => s.status === 'open' && s.checked_in > 0)
  return (
    <Section title="Broadcast a message">
      <div className="row" style={{ flexWrap: 'wrap' }}>
        <select className="input" value={f.target} onChange={(e) => setF({ ...f, target: e.target.value })}>
          {TARGETS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        {f.target === 'zone' && (
          <select className="input" value={f.zone_id} onChange={(e) => setF({ ...f, zone_id: e.target.value })}>
            <option value="">Zone…</option>
            {(hazards || []).map((z) => <option key={z.id} value={z.id}>{z.name || `Zone ${z.id}`}</option>)}
          </select>
        )}
        {f.target === 'shelter' && (
          <select className="input" value={f.shelter_id} onChange={(e) => setF({ ...f, shelter_id: e.target.value })}>
            <option value="">Shelter…</option>
            {open.map((s) => <option key={s.id} value={s.id}>{s.name.replace(/^DEMO /, '')} ({s.checked_in})</option>)}
          </select>
        )}
        <select className="input" style={{ width: 100 }} value={f.level} onChange={(e) => setF({ ...f, level: e.target.value })}>
          {LEVELS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </div>
      <div className="chips">{list.templates.map((t) => <button key={t.key} className="chip" onClick={() => setF({ ...f, text: t.text })}>{t.label}</button>)}</div>
      <textarea className="input" rows={3} maxLength={480} value={f.text} placeholder="Message (English fits 160 characters in one SMS; Tamil / Hindi 70)"
                onChange={(e) => setF({ ...f, text: e.target.value })} />
      {pv && (
        <div className="bc-preview">
          <div className="row small" style={{ flexWrap: 'wrap', gap: 10 }}>
            <span><b>{pv.recipients}</b> people</span>
            <span><Icon name="phone" size={12} /> {pv.app} in the app</span>
            <span><Icon name="sms" size={12} /> {pv.sms} by SMS{pv.sms_blocked ? ` (+${pv.sms_blocked} blocked)` : ''}</span>
            {f.target === 'teams' && <span>{pv.teams} team phones</span>}
            <span>{pv.encoding} · {pv.sms_parts_each} SMS each</span>
            {pv.sms_total > 0 && <span><b>{pv.sms_total}</b> SMS · ~₹{pv.est_cost_inr} · ~{pv.est_minutes} min to send</span>}
          </div>
          {pv.warnings.map((w) => <div key={w} className="small" style={{ color: '#B54708' }}><Icon name="alert" size={12} /> {w}</div>)}
        </div>
      )}
      <ConfirmButton className={`btn sm ${f.level === 'urgent' ? 'danger' : 'primary'}`} disabled={busy || !ready || (pv && pv.recipients === 0 && f.target !== 'teams')}
                     confirmLabel={`Confirm: send to ${pv ? (f.target === 'teams' ? 'all teams' : `${pv.recipients} people`) : '…'}`}
                     onConfirm={() => run(async () => { await api('POST', '/api/ops/broadcasts', body()); setF({ ...f, text: '' }) })}>
        <Icon name="send" size={13} /> Send broadcast</ConfirmButton>
      <ErrorLine error={error} />
      {list.history.length > 0 && (
        <div className="stack" style={{ gap: 4 }}>
          {list.history.slice(0, 6).map((b) => (
            <div key={b.id} className="bc-row small">
              <div className="row" style={{ justifyContent: 'space-between' }}>
                <span><Badge tone={b.level === 'urgent' ? 'red' : b.level === 'warning' ? 'amber' : 'neutral'}>{b.level}</Badge> {timeIST(b.at)} · {TARGETS.find(([k]) => k === b.target)?.[1] || b.target}</span>
                <span className="muted">seen {b.seen}/{b.app} in app{Object.keys(b.sms).length ? ` · SMS ${Object.entries(b.sms).map(([k, v]) => `${v} ${k}`).join(', ')}` : ''}</span>
              </div>
              <div className="muted">{b.text}</div>
            </div>
          ))}
        </div>
      )}
    </Section>
  )
}
