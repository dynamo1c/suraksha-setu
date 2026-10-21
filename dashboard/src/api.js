// Small helpers for talking to the Suraksha Setu API.
import { useEffect, useRef, useState } from 'react'

// ---------- official passcode ----------
// Officials unlock the dashboard with a passcode; it is sent as X-Official-Key on every call.
// The demo default is pre-filled so the demo is one click; change OFFICIAL_KEY in .env for real use.
export const DEFAULT_KEY = import.meta.env.VITE_OFFICIAL_KEY || 'suraksha2026'
const KEY_STORE = 'suraksha.officialKey'

function readKey() {
  try {
    return localStorage.getItem(KEY_STORE) || ''
  } catch {
    return ''
  }
}
let officialKey = readKey()
export const getKey = () => officialKey
export function setKey(k) {
  officialKey = k || ''
  try {
    if (officialKey) localStorage.setItem(KEY_STORE, officialKey)
    else localStorage.removeItem(KEY_STORE)
  } catch {
    // private window: the key just lasts for this tab
  }
}

export async function api(method, path, body, key = officialKey) {
  const headers = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (key) headers['X-Official-Key'] = key
  const res = await fetch(path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined })
  const data = res.status === 204 ? null : await res.json().catch(() => null)
  if (!res.ok) {
    const err = new Error(res.status === 401 ? 'Locked: unlock with the official passcode first' :
      data?.detail?.[0]?.msg || data?.detail || `${method} ${path} failed (${res.status})`)
    err.status = res.status
    throw err
  }
  return data
}

/** Checks a passcode against a protected endpoint. */
export async function checkKey(key) {
  try {
    await api('GET', '/api/ops/feed?limit=1', undefined, key)
    return true
  } catch (e) {
    if (e.status === 401) return false
    throw e
  }
}

export const get = (path) => api('GET', path)

// Conditional polling: the API tags every JSON answer with an ETag; asking again with it costs a
// 304 and no body. An unchanged answer is returned as the SAME object, so React and the map can
// skip everything that did not change (see MapView SOURCES).
const tagged = new Map() // path -> { etag, key, data }
export async function getFresh(path, key = officialKey) {
  const prev = tagged.get(path)
  const headers = {}
  if (key) headers['X-Official-Key'] = key
  if (prev?.etag && prev.key === key) headers['If-None-Match'] = prev.etag
  const res = await fetch(path, { headers, cache: 'no-store' })
  if (res.status === 304 && prev) return prev.data
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    tagged.delete(path)
    const err = new Error(`GET ${path} failed (${res.status})`)
    err.status = res.status
    throw err
  }
  const etag = res.headers.get('ETag')
  if (etag) tagged.set(path, { etag, key, data })
  return data
}

// Everything the map and side panels show, fetched together.
const SOURCES = {
  clock: '/api/ops/clock',
  scenarios: '/api/scenarios',
  emergency: '/api/emergencies/active',
  hazards: '/api/hazards',
  shelters: '/api/shelters',
  roads: '/api/roads',
  sensors: '/api/sensors',
  storm: '/api/data/storm',
  rivers: '/api/data/rivers',
  severity: '/api/data/severity',
  weather: '/api/data/weather',
  risk: '/api/roads/risk',
  // These need the official passcode (they hold names, phone numbers and locations).
  feed: '/api/ops/feed?limit=60',
  changes: '/api/ops/route-changes?limit=500',
  routenet: '/api/ops/route-network',
  // These answer 409 when no emergency is active; they then simply stay empty.
  tasks: '/api/ops/rescue-tasks',
  people: '/api/ops/people',
  recon: '/api/ops/reconciliation',
  callbacks: '/api/ops/sos-callbacks',
  reports: '/api/ops/reports',          // citizen reports from the app (Wire v1 REPORT flag)
  teams: '/api/teams',                  // rescue teams (docs/RESCUE_CONTRACT.md)
}
// Asked for only once unlocked: without the passcode they answer 401 on every poll.
const PRIVATE = new Set(['feed', 'changes', 'tasks', 'people', 'callbacks', 'reports', 'teams'])

/** What a citizen reported seeing (core/wire.py REPORT_KINDS). */
export const REPORT_LABEL = {
  flooded_road: 'Flooded road', landslide: 'Landslide', tree_obstacle: 'Fallen tree / obstacle', building_collapse: 'Building collapse',
  fire: 'Fire', live_wire: 'Live electric wire', people_trapped: 'People trapped', other: 'Other',
}

/**
 * Keeps the dashboard data fresh. Data depends on the replay clock, which moves
 * by itself, so we poll every `everyMs`; WebSocket events trigger an immediate refresh.
 */
// Events that need no refresh of their own (services/live.py MINOR): pings, logged SMS, team positions.
const MINOR_EVENTS = new Set(['ping_wire', 'ping_sms', 'team_pos'])

// "Now" on the replay clock (last /api/ops/clock answer moved on by its speed): a team or a phone
// last seen in the replayed December 2023 is minutes ago, not years.
let lastClock = null
export const clockNowMs = () => (lastClock ? lastClock.at + (Date.now() - lastClock.got) * lastClock.speed : Date.now())
/** Whole minutes since `iso` on the replay clock, or null (unknown, or stamped after "now"). */
export const minsSince = (iso) => {
  if (!iso) return null
  const m = Math.round((clockNowMs() - new Date(iso).getTime()) / 60000)
  return m < -1 ? null : Math.max(0, m)
}
export const agoText = (m) => (m === null ? '—' : m < 1 ? 'just now' : m < 120 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`)

export function useLiveData(everyMs = 5000, key = '') {
  const [data, setData] = useState({})
  const [error, setError] = useState(null)
  const [connected, setConnected] = useState(false)
  const busy = useRef(false)

  const refresh = useRef(async () => {})
  refresh.current = async () => {
    if (busy.current) return
    busy.current = true
    try {
      const entries = await Promise.all(
        Object.entries(SOURCES).map(async ([k, p]) => [k, key || !PRIVATE.has(k) ? await getFresh(p, key).catch(() => null) : null]),
      )
      // Keep the previous object when nothing at all changed: no re-render on a quiet poll.
      const clk = entries.find(([k]) => k === 'clock')?.[1]
      if (clk?.now) lastClock = { at: new Date(clk.now).getTime(), speed: clk.speed || 1, got: Date.now() }
      setData((old) => (entries.every(([k, v]) => old[k] === v) ? old : Object.fromEntries(entries)))
      setError(entries.every(([, v]) => v === null) ? 'API not reachable' : null)
    } finally {
      busy.current = false
    }
  }

  useEffect(() => {
    refresh.current()
    // With the live socket open, changes arrive as events: the poll is only a backstop (and keeps the
    // replay clock moving on screen), so it slows down; without it, poll every `everyMs`.
    let timer = setInterval(() => refresh.current(), everyMs)
    // A replay running faster than real time: refresh every 3 s, so walking people and moving teams
    // glide continuously on the map instead of jumping a quarter of an hour at a time.
    const fast = setInterval(() => { if ((lastClock?.speed || 1) > 1) refresh.current() }, 3000)
    const pace = (ms) => { clearInterval(timer); timer = setInterval(() => refresh.current(), ms) }

    let ws
    let retry
    let burst
    // The live socket needs the passcode too; locked, the 5 s poll keeps the map fresh.
    const open = () => {
      if (!key) return
      ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?key=${encodeURIComponent(key)}`)
      ws.onopen = () => { setConnected(true); pace(Math.max(everyMs, 15000)) }
      // A burst of events (10 team fixes, a detector run) = one refresh, a moment later; a steady stream
      // still refreshes every 2 s (a pure debounce never fired while hundreds of phones were reporting).
      // Location fixes and moving teams alone wait for the next refresh.
      let first = 0
      ws.onmessage = (m) => {
        let ev = ''
        try { ev = JSON.parse(m.data).event } catch { /* not JSON */ }
        if (MINOR_EVENTS.has(ev)) return
        const now = Date.now()
        if (!burst) first = now
        clearTimeout(burst)
        burst = setTimeout(() => { burst = null; refresh.current() }, now - first > 1600 ? 0 : 400)
      }
      ws.onclose = () => {
        setConnected(false)
        pace(everyMs)
        retry = setTimeout(open, 3000)
      }
    }
    open()
    return () => {
      clearInterval(timer)
      clearInterval(fast)
      clearTimeout(retry)
      clearTimeout(burst)
      if (ws) {
        ws.onclose = null
        ws.close()
      }
    }
  }, [everyMs, key])

  return { data, error, connected, refresh: () => refresh.current() }
}

/** Live All-India feeds; the API caches them for an hour, so a slow poll is plenty. */
export function useLiveOverview(enabled, everyMs = 60000) {
  const [live, setLive] = useState(null)
  useEffect(() => {
    if (!enabled) return undefined
    let stop = false
    const load = () => getFresh('/api/live/overview').then((d) => !stop && setLive(d)).catch(() => {})
    load()
    const t = setInterval(load, everyMs)
    return () => {
      stop = true
      clearInterval(t)
    }
  }, [enabled, everyMs])
  return live
}

// ---------- formatting ----------

const IST_OFFSET_MS = 5.5 * 3600 * 1000

/** "4 Dec 2023, 17:30 IST" */
export function fmtIST(iso) {
  if (!iso) return '-'
  const d = new Date(new Date(iso).getTime() + IST_OFFSET_MS)
  const mon = d.toLocaleString('en-GB', { month: 'short', timeZone: 'UTC' })
  const hh = String(d.getUTCHours()).padStart(2, '0')
  const mm = String(d.getUTCMinutes()).padStart(2, '0')
  return `${d.getUTCDate()} ${mon} ${d.getUTCFullYear()}, ${hh}:${mm} IST`
}

/** IST wall-clock text like "2023-12-04T17:30" to a UTC ISO string. */
export function istToUtcIso(local) {
  return new Date(new Date(local + ':00Z').getTime() - IST_OFFSET_MS).toISOString()
}

export const IMD_GRADES = {
  D: 'Depression',
  DD: 'Deep Depression',
  CS: 'Cyclonic Storm',
  SCS: 'Severe Cyclonic Storm',
  VSCS: 'Very Severe Cyclonic Storm',
  ESCS: 'Extremely Severe Cyclonic Storm',
  SUCS: 'Super Cyclonic Storm',
}

// "Light Neutral Slate" semantic colours (keep in sync with index.css).
export const C = {
  ink: '#0F172A', muted: '#64748B', line: '#E2E8F0',
  blue: '#2563EB', green: '#059669', amber: '#D97706', red: '#DC2626', violet: '#7C3AED', teal: '#0D9488',
}

export const PERSON_COLORS = {
  RESCUE: C.red,
  WATCH: C.amber,
  OK: C.blue,
  SAFE: C.green,
  UNKNOWN: '#94A3B8',
}

export const SUPPLY_LEVELS = ['ok', 'low', 'out', 'unknown']
export const SUPPLY_COLORS = { ok: C.green, low: C.amber, out: C.red, unknown: '#94A3B8' }

// Google Flood Hub style gauge severities.
export const GAUGE_COLORS = { NORMAL: C.green, WARNING: C.amber, DANGER: '#EA580C', EXTREME_DANGER: C.red }
export const GAUGE_LABEL = { NORMAL: 'Normal', WARNING: 'Warning', DANGER: 'Danger', EXTREME_DANGER: 'Extreme danger' }
export const TREND_ARROW = { RISING: '↑', STEADY: '→', FALLING: '↓' }
export const GAUGE_RANK = { NORMAL: 0, WARNING: 1, DANGER: 2, EXTREME_DANGER: 3 }

// Camera presets for the region chips: [west, south, east, north].
export const REGIONS = [
  ['india', 'All India', [68, 7, 97, 35]],
  ['chennai', 'Chennai tactical', [80.0, 12.8, 80.33, 13.15]],
  ['kerala', 'Kerala', [74.8, 8.2, 77.5, 12.9]],
  ['karnataka', 'Karnataka', [74.0, 11.5, 78.6, 18.5]],
  ['odisha', 'Odisha coast', [84.5, 19.0, 87.6, 22.6]],
  ['assam', 'Assam', [89.6, 24.1, 96.1, 28.0]],
]
export const inBbox = (lat, lon, [w, s, e, n]) => lon >= w && lon <= e && lat >= s && lat <= n

export const LEVEL_COLORS = {
  LOW: C.green,
  MODERATE: '#CA8A04',
  HIGH: '#EA580C',
  SEVERE: C.red,
}

/** "08:30" IST from an ISO time. */
export const timeIST = (iso) => (iso ? fmtIST(iso).split(', ')[1].replace(' IST', '') : '-')

/** Shelter load: allocated people (incl. those already inside) over capacity. */
export const shelterFill = (s) => (s.capacity ? s.assigned / s.capacity : 1)
export const shelterTone = (s) => (s.status === 'closed' || shelterFill(s) >= 1 ? 'red' : shelterFill(s) > 0.8 ? 'amber' : 'blue')
export const lowSupplies = (s) => ['food', 'water', 'medical', 'power'].filter((k) => ['low', 'out'].includes(s.supplies?.[k]))
