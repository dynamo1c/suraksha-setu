// Suraksha Setu command dashboard: map on the right, situation + operations on the left.
import { useState } from 'react'
import Legend from './Legend'
import MapView from './MapView'
import { api, getKey, setKey, useLiveData } from './api'
import {
  CallbacksPanel, FeedPanel, LoginBar, ReconPanel, RescuePanel, RoadRiskPanel, SelectedPanel, ToolsPanel, useMapTools,
} from './ops'
import { ReplayClock, RiversPanel, SeverityPanel, SheltersPanel, StormPanel } from './panels'

const TABS = [
  ['ops', 'Rescue'],
  ['roads', 'Road risk'],
  ['feed', 'SMS & sensors'],
  ['hazard', 'Hazard data'],
]

export default function App() {
  const [officialKey, setOfficialKey] = useState(getKey())
  const { data, error, connected, refresh } = useLiveData(5000, officialKey)
  const [focus, setFocus] = useState(null)
  const [selected, setSelected] = useState(null)
  const [tab, setTab] = useState('ops')
  const [hidden, setHidden] = useState({})
  const tools = useMapTools(refresh)
  const em = data.emergency
  const goTo = (f) => setFocus({ ...f, t: Date.now() })
  const onKey = (k) => {
    setKey(k)
    setOfficialKey(k)
  }
  const blockRisk = (id) => api('POST', `/api/roads/risk/${id}/block`).then(refresh).catch((e) => window.alert(e.message))
  const highRisk = (data.risk?.corridors || []).filter((c) => (c.level === 'HIGH' || c.level === 'SEVERE') && !c.block_id).length
  const label = { ops: data.tasks?.length || 0, roads: highRisk, feed: data.feed?.length || 0 }

  return (
    <div className="app">
      <aside className="sidebar">
        <header>
          <h1>Suraksha Setu</h1>
          <div className="subtitle">Command dashboard</div>
          <LoginBar officialKey={officialKey} onKey={onKey} />
          <div className={`status ${em ? 'emergency' : ''}`}>
            {em ? `EMERGENCY: ${em.name}` : 'No emergency declared'}
          </div>
          <div className="muted small">
            {error ? <span className="danger">{error}</span> : !officialKey ? '🔒 view only: unlock to act and see people'
              : connected ? '● live updates on' : '○ reconnecting…'}
          </div>
        </header>
        <ReplayClock clock={data.clock} onChange={refresh} />
        <ToolsPanel t={tools} emergency={em} refresh={refresh} />
        <SelectedPanel key={selected ? `${selected.layer}:${selected.props.id}` : 'none'}
                       selected={selected} data={data} refresh={refresh} onClose={() => setSelected(null)} />

        <nav className="tabs">
          {TABS.map(([k, name]) => (
            <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>
              {name}{label[k] ? ` (${label[k]})` : ''}
            </button>
          ))}
        </nav>

        {tab === 'ops' && (
          <>
            <CallbacksPanel callbacks={data.callbacks} />
            <RescuePanel tasks={data.tasks} emergency={em} refresh={refresh} onFocus={goTo} />
            <ReconPanel recon={data.recon} />
            <SheltersPanel shelters={data.shelters} onFocus={goTo} />
            {!em && <p className="muted small">Declare an emergency to start rescue operations.</p>}
          </>
        )}
        {tab === 'roads' && <RoadRiskPanel risk={data.risk} refresh={refresh} onFocus={goTo} />}
        {tab === 'feed' && <FeedPanel feed={data.feed} locked={!officialKey} />}
        {tab === 'hazard' && (
          <>
            <StormPanel storm={data.storm} onShow={() => goTo({ kind: 'storm' })} />
            <SeverityPanel severity={data.severity} onFocus={goTo} refresh={refresh} />
            <RiversPanel rivers={data.rivers} />
          </>
        )}
        <p className="muted small footnote">
          DEMO data: shelters, flood zones and road corridors are approximate. Weather: Open-Meteo (ECMWF IFS). Rivers: GloFAS.
          Track: IBTrACS.
        </p>
      </aside>
      <main>
        <MapView data={data} focus={focus} tool={tools.tool} onMapClick={tools.onMapClick}
                 onSelect={setSelected} onBlockRisk={blockRisk} draft={tools.draft} hidden={hidden} />
        <Legend hidden={hidden} setHidden={setHidden} />
        <button className="map-btn" onClick={() => goTo({ kind: 'city' })}>Chennai</button>
        {tools.tool && <div className="tool-banner">Tool active: click on the map · <button className="link" onClick={() => tools.setTool(tools.tool)}>stop</button></div>}
      </main>
    </div>
  )
}
