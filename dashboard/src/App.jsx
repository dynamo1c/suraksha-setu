// Suraksha Setu command center: top bar, map with floating tools / layers / replay dock,
// and the operations dock on the right (selected-item inspector + 5 tabs).
import { useState } from 'react'
import Inspector from './Inspector'
import Legend from './Legend'
import { ToolPanel, ToolRail, useMapTools } from './MapTools'
import MapView from './MapView'
import ReplayDock from './ReplayDock'
import TopBar from './TopBar'
import { getKey, setKey, useLiveData } from './api'
import { FeedTab, RescueTab, RoadsTab, SheltersTab } from './ops'
import { IntelTab } from './panels'

export default function App() {
  const [officialKey, setOfficialKey] = useState(getKey())
  const { data, error, refresh } = useLiveData(5000, officialKey)
  const [focus, setFocus] = useState(null)
  const [selected, setSelectedState] = useState(null)
  const [tab, setTab] = useState('rescue')
  const [hidden, setHidden] = useState({ grid: true })
  const tools = useMapTools(refresh)
  const em = data.emergency
  const locked = !officialKey
  const fly = (f) => setFocus({ ...f, t: Date.now() })
  const onKey = (k) => {
    setKey(k)
    setOfficialKey(k)
  }
  const setSelected = (s) => {
    setSelectedState(s)
    if (s && s.layer === 'risk') setTab('roads')
  }

  const highRisk = (data.risk?.corridors || []).filter((c) => (c.level === 'HIGH' || c.level === 'SEVERE') && !c.block_id).length
  const tabs = [
    ['rescue', 'Rescue', data.tasks?.length || 0, 'red'],
    ['shelters', 'Shelters', data.shelters?.length || 0, ''],
    ['roads', 'Roads', highRisk, highRisk ? 'amber' : ''],
    ['feed', 'SMS & IoT', (data.feed?.length || 0), ''],
    ['intel', 'Hazards & Intel', null, ''],
  ]
  const blockedCount = (data.roads || []).filter((r) => r.status === 'blocked' || r.status === 'flooded').length
  const common = { refresh, onSelect: setSelected, onFly: fly, selected }

  return (
    <div className="cc">
      <TopBar data={data} officialKey={officialKey} onKey={onKey} onTab={setTab} refresh={refresh}
              onFit={() => fly({ kind: 'city' })} onDeclare={() => tools.setTool('emergency')} />
      <div className="cc-body">
        <main className="cc-map">
          <MapView data={data} focus={focus} tool={tools.tool} onMapClick={tools.onMapClick} onSelect={setSelected}
                   selected={selected} draft={tools.draft} routes={tools.routeLines} hidden={hidden} />
          <ToolRail t={tools} emergency={em} />
          <ToolPanel t={tools} blockedCount={blockedCount} />
          <Legend hidden={hidden} setHidden={setHidden} data={data} />
          <ReplayDock clock={data.clock} onChange={refresh} />
          {error && <div className="map-banner" style={{ background: 'var(--red)' }}>{error}</div>}
        </main>
        <aside className="dock" aria-label="Operations">
          <Inspector selected={selected} data={data} refresh={refresh} onClose={() => setSelectedState(null)} onFly={fly} />
          <nav className="tabs" role="tablist">
            {tabs.map(([k, label, n, tone]) => (
              <button key={k} role="tab" aria-selected={tab === k} className={`tab ${tab === k ? 'on' : ''}`} onClick={() => setTab(k)}>
                {label}{n ? <span className={`count ${tone}`}>{n}</span> : null}
              </button>
            ))}
          </nav>
          <div className="tab-body">
            {tab === 'rescue' && <RescueTab tasks={data.tasks} callbacks={data.callbacks} emergency={em} locked={locked} {...common} />}
            {tab === 'shelters' && <SheltersTab shelters={data.shelters} {...common} />}
            {tab === 'roads' && <RoadsTab risk={data.risk} roads={data.roads} {...common} />}
            {tab === 'feed' && <FeedTab sensors={data.sensors} feed={data.feed} locked={locked} {...common} />}
            {tab === 'intel' && (
              <IntelTab hazards={data.hazards} severity={data.severity} storm={data.storm} rivers={data.rivers} emergency={em}
                        onDrawHazard={() => tools.setTool('hazard')} onShowTrack={() => fly({ kind: 'storm' })} {...common} />
            )}
          </div>
        </aside>
      </div>
    </div>
  )
}
