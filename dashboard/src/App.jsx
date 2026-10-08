// Suraksha Setu command dashboard: map on the right, situation + operations on the left.
import { useState } from 'react'
import Legend from './Legend'
import MapView from './MapView'
import { useLiveData } from './api'
import { CallbacksPanel, ReconPanel, RescuePanel, SelectedPanel, ToolsPanel, useMapTools } from './ops'
import { ReplayClock, RiversPanel, SeverityPanel, SheltersPanel, StormPanel } from './panels'

export default function App() {
  const { data, error, connected, refresh } = useLiveData(5000)
  const [focus, setFocus] = useState(null)
  const [selected, setSelected] = useState(null)
  const [tab, setTab] = useState('ops')
  const [hidden, setHidden] = useState({})
  const tools = useMapTools(refresh)
  const em = data.emergency
  const goTo = (f) => setFocus({ ...f, t: Date.now() })

  return (
    <div className="app">
      <aside className="sidebar">
        <header>
          <h1>Suraksha Setu</h1>
          <div className="subtitle">Command dashboard</div>
          <div className={`status ${em ? 'emergency' : ''}`}>
            {em ? `EMERGENCY: ${em.name}` : 'No emergency declared'}
          </div>
          <div className="muted small">
            {error ? <span className="danger">{error}</span> : connected ? '● live updates on' : '○ reconnecting…'}
          </div>
        </header>
        <ReplayClock clock={data.clock} onChange={refresh} />
        <ToolsPanel t={tools} emergency={em} refresh={refresh} />
        <SelectedPanel key={selected ? `${selected.layer}:${selected.props.id}` : 'none'}
                       selected={selected} data={data} refresh={refresh} onClose={() => setSelected(null)} />

        <nav className="tabs">
          <button className={tab === 'ops' ? 'on' : ''} onClick={() => setTab('ops')}>
            Rescue{data.tasks?.length ? ` (${data.tasks.length})` : ''}
          </button>
          <button className={tab === 'hazard' ? 'on' : ''} onClick={() => setTab('hazard')}>Hazard data</button>
        </nav>

        {tab === 'ops' ? (
          <>
            <CallbacksPanel callbacks={data.callbacks} />
            <RescuePanel tasks={data.tasks} emergency={em} refresh={refresh} onFocus={goTo} />
            <ReconPanel recon={data.recon} />
            <SheltersPanel shelters={data.shelters} />
            {!em && <p className="muted small">Declare an emergency to start rescue operations.</p>}
          </>
        ) : (
          <>
            <StormPanel storm={data.storm} onShow={() => goTo({ kind: 'storm' })} />
            <SeverityPanel severity={data.severity} onFocus={goTo} />
            <RiversPanel rivers={data.rivers} />
          </>
        )}
        <p className="muted small footnote">
          DEMO data: shelters and flood zones are approximate. Weather: Open-Meteo (ECMWF IFS). Rivers: GloFAS. Track: IBTrACS.
        </p>
      </aside>
      <main>
        <MapView data={data} focus={focus} tool={tools.tool} onMapClick={tools.onMapClick}
                 onSelect={setSelected} draft={tools.draft} hidden={hidden} />
        <Legend hidden={hidden} setHidden={setHidden} />
        <button className="map-btn" onClick={() => goTo({ kind: 'city' })}>Chennai</button>
        {tools.tool && <div className="tool-banner">Tool active: click on the map · <button className="link" onClick={() => tools.setTool(tools.tool)}>stop</button></div>}
      </main>
    </div>
  )
}
