// Suraksha Setu command center: top bar, map with floating tools / layers / weather / timeline,
// and the operations dock on the right (selected-item inspector + 5 tabs).
// Two modes: the live All-India monitor, or a past disaster replayed from the archive.
import Director, { useDirectorKey } from './Director'
import WarningCard, { useWarning } from './Warning'
import { useEffect, useMemo, useState } from 'react'
import Inspector from './Inspector'
import Legend from './Legend'
import { LiveBar, LiveTab, RegionChips, ScenarioCard } from './LivePanels'
import { ToolPanel, ToolRail, useMapTools } from './MapTools'
import MapView from './MapView'
import ReplayDock from './ReplayDock'
import TopBar from './TopBar'
import WeatherOverlay, { WeatherSwitcher } from './WeatherOverlay'
import { api, getKey, inBbox, REGIONS, setKey, useLiveData, useLiveOverview } from './api'
import { Directory, OfficialListImport, ShelterPlan } from './Facilities'
import { FeedTab, RescueTab, RoadsTab, SheltersTab } from './ops'
import { IntelTab } from './panels'
import { EvacuationTab } from './Evacuation'

const bounds = ([w, s, e, n]) => [[w, s], [e, n]]
const DEFAULT_TAB = { live: 'live', michaung_2023: 'rescue' }

const DOCK_KEY = 'suraksha.dockWidth'
const DOCK_MIN = 460
const DOCK_DEFAULT = 500

/** The right panel's width: drag its edge (min 460 px, max half the window), remembered; double-click resets. */
function useDock(map) {
  // `want` is what the official dragged to (remembered); the window only limits what is shown, never what is saved
  const [want, setWant] = useState(() => {
    try { return Number(localStorage.getItem(DOCK_KEY)) || DOCK_DEFAULT } catch { return DOCK_DEFAULT }
  })
  const [winW, setWinW] = useState(window.innerWidth)
  const clamp = (w, ww = window.innerWidth) => Math.round(Math.max(Math.min(DOCK_MIN, ww * 0.4), Math.min(w, ww * 0.5)))
  const width = clamp(want, winW)
  useEffect(() => { try { localStorage.setItem(DOCK_KEY, String(want)) } catch { /* private tab */ } }, [want])
  useEffect(() => { map?.resize() }, [width, map])
  useEffect(() => {
    const on = () => setWinW(window.innerWidth)
    window.addEventListener('resize', on)
    return () => window.removeEventListener('resize', on)
  }, [])
  const start = (e) => {
    e.preventDefault()
    const move = (ev) => setWant(clamp(window.innerWidth - ev.clientX))
    const up = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); document.body.classList.remove('resizing') }
    document.body.classList.add('resizing')
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }
  return { width, start, reset: () => setWant(DOCK_DEFAULT) }
}

export default function App() {
  const [officialKey, setOfficialKey] = useState(getKey())
  const { data, error, refresh } = useLiveData(5000, officialKey)
  const [focus, setFocus] = useState(null)
  const [selected, setSelectedState] = useState(null)
  const [tab, setTab] = useState('live')
  const [hidden, setHidden] = useState({ grid: true, facilities: true })
  const [weather, setWeather] = useState('wind')
  const [map, setMap] = useState(null)
  const dock = useDock(map)
  const [highlight, setHighlight] = useState(null)       // a household's route shown from the reroute log
  const [facilities, setFacilities] = useState([])        // directory entries in the current map view
  const [facTick, setFacTick] = useState(0)
  const [shelterView, setShelterView] = useState('active') // active | plan | directory
  const tools = useMapTools(refresh)
  const em = data.emergency
  const warning = useWarning(em?.id ?? 0)
  const [director, setDirector] = useDirectorKey()
  const locked = !officialKey
  const mode = data.scenarios?.current
  const scenario = data.scenarios?.scenarios?.find((s) => s.id === mode)
  const isLive = mode === 'live'
  const live = useLiveOverview(isLive)
  const fly = (f) => setFocus({ ...f, t: Date.now() })
  const onKey = (k) => {
    setKey(k)
    setOfficialKey(k)
  }
  const setSelected = (s) => {
    setSelectedState(s)
    if (s && s.layer === 'risk') setTab('roads')
  }

  // A new mode: its camera (a jump on first load, a flight after a switch), its default tab,
  // nothing selected. Past disasters other than Michaung have no citizens on the map, so their
  // severity grid (rain + rivers) is shown to make the event visible; it stays off elsewhere.
  const [firstMode, setFirstMode] = useState(true)
  useEffect(() => {
    if (!scenario) return
    // the tactical replay opens on the city where the people are, not the whole storm region
    const box = scenario.tactical ? REGIONS.find((r) => r[0] === 'chennai')[2] : scenario.bbox
    setFocus({ kind: 'bounds', bounds: bounds(box), instant: firstMode, t: Date.now() })
    setFirstMode(false)
    setTab(DEFAULT_TAB[scenario.id] || 'intel')
    setSelectedState(null)
    setHidden((h) => ({ ...h, grid: scenario.id === 'live' || scenario.tactical }))
  }, [mode]) // eslint-disable-line react-hooks/exhaustive-deps

  // During an emergency only ITS shelters (boundary + 3 km, `in_scope` from the API); otherwise the
  // region on screen (live mode: all, they stand by).
  const shelters = useMemo(() => (data.shelters || []).filter((s) => (data.emergency ? s.in_scope !== false
    : isLive || !scenario || inBbox(s.lat, s.lon, scenario.bbox))), [data.shelters, data.emergency, isLive, scenario])
  // Just declared a live emergency (shelters were chosen while declaring): show its shelters.
  const [seenEm, setSeenEm] = useState(null)
  useEffect(() => {
    const id = data.emergency?.id ?? null
    if (id === seenEm) return
    setSeenEm(id)
    const fresh = data.emergency && data.emergency.scenario === 'live' && Date.now() - new Date(data.emergency.declared_at).getTime() < 120000
    if (seenEm !== null && fresh) {
      setTab('shelters')
      setShelterView('active')
    }
  }, [data.emergency?.id]) // eslint-disable-line react-hooks/exhaustive-deps
  // Declaring, shelter step: frame the drawn area to the right of the (wide) tool panel.
  useEffect(() => {
    if (tools.declStep !== 'shelters' || tools.ring.length < 3) return
    const lons = tools.ring.map((p) => p.lon), lats = tools.ring.map((p) => p.lat)
    const w = map?.getContainer().clientWidth || 1000
    setFocus({ kind: 'bounds', bounds: [[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
      padding: { left: Math.min(530, w * 0.55), top: 70, right: 50, bottom: 110 }, t: Date.now() })
  }, [tools.declStep]) // eslint-disable-line react-hooks/exhaustive-deps
  // Directory points in view (zoom 11+), refreshed when the map stops moving or shelters change.
  useEffect(() => {
    if (!map) return undefined
    const load = () => {
      if (map.getZoom() < 11) { setFacilities([]); return }
      const b = map.getBounds()
      api('GET', `/api/facilities?bbox=${b.getWest()},${b.getSouth()},${b.getEast()},${b.getNorth()}&limit=4000`)
        .then((r) => setFacilities(r.facilities)).catch(() => {})
    }
    load()
    map.on('moveend', load)
    return () => map.off('moveend', load)
  }, [map, facTick, data.shelters?.length])
  const view = useMemo(() => ({ ...data, shelters, live: isLive ? live : null, highlight, facilities }),
    [data, shelters, isLive, live, highlight, facilities])
  const chennaiShelters = (data.shelters || []).filter((s) => inBbox(s.lat, s.lon, [79.95, 12.75, 80.4, 13.3])).length

  const highRisk = (data.risk?.corridors || []).filter((c) => (c.level === 'HIGH' || c.level === 'SEVERE') && !c.block_id).length
  const warnGauges = live ? live.gauges.filter((g) => g.severity !== 'NORMAL' || g.forecast_severity !== 'NORMAL').length : 0
  const tabs = [
    ...(isLive ? [['live', 'Live India', warnGauges, 'amber']] : []),
    ['rescue', 'Rescue', data.tasks?.length || 0, 'red'],
    ...(em ? [['evac', 'Evacuation', null, '']] : []),
    ['shelters', 'Shelters', shelters.length, ''],
    ['roads', 'Roads', (data.changes?.length || 0) || highRisk, data.changes?.length ? 'red' : highRisk ? 'amber' : ''],
    ['feed', 'Reports & SMS', (data.reports?.length || 0) + (data.feed?.length || 0), (data.reports || []).some((r) => r.status === 'new') ? 'amber' : ''],
    ...(isLive ? [] : [['intel', 'Hazards & Intel', null, '']]),
  ]
  const blockedCount = (data.roads || []).filter((r) => r.status === 'blocked' || r.status === 'flooded').length
  const common = { refresh, onSelect: setSelected, onFly: fly, selected }
  const michaung = () => api('POST', '/api/scenarios/select', { id: 'michaung_2023' }).then(refresh).catch((e) => console.error('Run Michaung simulation failed:', e.message))

  return (
    <div className="cc">
      <TopBar data={data} live={live} scenario={scenario} officialKey={officialKey} onKey={onKey} onTab={setTab} refresh={refresh}
              onFit={() => scenario && fly({ kind: 'bounds', bounds: bounds(scenario.bbox) })} onDeclare={() => tools.setTool('emergency')}
              onSwitched={refresh} />
      <div className="cc-body">
        <main className="cc-map">
          <MapView data={view} focus={focus} tool={tools.tool} onMapClick={tools.onMapClick} onSelect={setSelected} onMap={setMap}
                   pick={tools.picked?.coords} roadMode={tools.roadMode} editor={tools.editor} planning={tools.planning}
                   selected={selected} draft={tools.draft} routes={tools.routeLines} hidden={hidden} />
          {isLive && <WeatherOverlay map={map} grid={live?.grid} outer={live?.grid_outer} layer={weather} />}
          <ToolRail t={tools} emergency={em} />
          <ToolPanel t={tools} blockedCount={blockedCount} />
          {!tools.tool && <RegionChips onFly={fly} shelters={chennaiShelters} />}
          <Director open={director} onClose={() => setDirector(false)} refresh={refresh} locked={locked} />
          {!tools.tool && !em && <WarningCard w={warning} onFly={fly}
                                             onReview={(ring, w) => tools.declareWith(ring, `${w.storm ? `Cyclone ${w.storm.name}` : 'Flood'} - Chennai`)} />}
          <div className="left-stack">
            {isLive && <WeatherSwitcher map={map} grid={live?.grid} outer={live?.grid_outer} layer={weather} setLayer={setWeather}
                                        status={live ? `live ${new Date(live.fetched_at?.weather || live.generated_at).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}` : 'loading'} />}
            <Legend hidden={hidden} setHidden={setHidden} data={view} isLive={isLive} />
          </div>
          {isLive ? (
            <LiveBar live={live} layer={weather} canSimulate={!locked}
                     onChennai={() => fly({ kind: 'bounds', bounds: [[79.95, 12.75], [80.4, 13.3]] })} onMichaung={michaung} />
          ) : (
            <ReplayDock clock={data.clock} onChange={refresh} chapters={scenario?.chapters || []}
                        title={scenario ? `${scenario.short} · ${scenario.when}` : ''} />
          )}
          {error && <div className="map-banner" style={{ background: 'var(--red)' }}>{error}</div>}
        </main>
        <div className="dock-split" role="separator" aria-orientation="vertical" title="Drag to resize the panel"
             onPointerDown={dock.start} onDoubleClick={dock.reset} />
        <aside className="dock" aria-label="Operations" style={{ width: dock.width }}>
          <Inspector selected={selected} data={view} refresh={refresh} onClose={() => setSelectedState(null)} onFly={fly}
                     onReshape={(h) => { setSelectedState(null); tools.startEdit(h) }}
                     backLabel={(tabs.find(([k]) => k === tab) || [])[1]}
                     fallback={<>
          <nav className="tabs" role="tablist">
            {tabs.map(([k, label, n, tone]) => (
              <button key={k} role="tab" aria-selected={tab === k} className={`tab ${tab === k ? 'on' : ''}`} onClick={() => setTab(k)}>
                {label}{n ? <span className={`count ${tone}`}>{n}</span> : null}
              </button>
            ))}
          </nav>
          <div className="tab-body">
            {tab === 'live' && <LiveTab live={live} {...common} />}
            {tab === 'rescue' && <RescueTab tasks={data.tasks} teams={data.teams} callbacks={data.callbacks} emergency={em} locked={locked} scenario={scenario} {...common}
                                               onAreaTool={() => tools.setTool('sosarea')} />}
            {tab === 'shelters' && (
              <>
                <div className="seg">
                  {[['active', `${em ? 'This emergency' : 'All'} (${shelters.length})`], ['plan', em ? 'Plan shelters' : 'Plan from boundary'], ['directory', 'Directory']].map(([k, label]) => (
                    <button key={k} className={shelterView === k ? 'on' : ''} onClick={() => setShelterView(k)}>{label}</button>
                  ))}
                </div>
                {shelterView === 'active' && <SheltersTab shelters={shelters} scenario={scenario} emergency={em} onDeploy={() => setTab('intel')} {...common} />}
                {shelterView === 'plan' && (em ? <ShelterPlan emergency={em} tick={facTick} {...common} onTool={tools.setTool} refresh={() => { refresh(); setFacTick((x) => x + 1) }} />
                  : <p className="muted small">Declare an emergency (draw its boundary) first; the shelters and hospitals inside it are listed here.</p>)}
                {shelterView === 'directory' && (
                  <>
                    <Directory onFly={fly} onSelect={setSelected} />
                    {!locked && <OfficialListImport refresh={() => { refresh(); setFacTick((x) => x + 1) }} />}
                  </>
                )}
              </>
            )}
            {tab === 'evac' && <EvacuationTab emergency={em} locked={locked} {...common} />}
            {tab === 'roads' && <RoadsTab risk={data.risk} roads={data.roads} scenario={scenario} changes={data.changes}
                                          onRoute={setHighlight} highlight={highlight} {...common} />}
            {tab === 'feed' && <FeedTab sensors={data.sensors} feed={data.feed} reports={data.reports} hazards={data.hazards} shelters={shelters} emergency={em} locked={locked} {...common} />}
            {tab === 'intel' && (
              <>
                {scenario && !scenario.tactical && <ScenarioCard s={scenario} refresh={refresh} onFly={fly} />}
                <IntelTab hazards={data.hazards} severity={data.severity} storm={data.storm} rivers={data.rivers} emergency={em}
                          onDrawHazard={() => tools.setTool('hazard')} onShowTrack={() => fly({ kind: 'storm' })} {...common} />
              </>
            )}
          </div>
                     </>} />
        </aside>
      </div>
    </div>
  )
}
