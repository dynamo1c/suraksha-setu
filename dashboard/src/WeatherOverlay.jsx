// Windy-style weather canvas over the map: a smooth colour field (wind, rain, gusts or
// pressure, bilinear-interpolated from the live 3 degree grid) plus flowing wind particles.
// Two canvases sit on top of the MapLibre canvas with pointer-events off; they redraw from
// the map's bounds every frame, so they stay locked to the map while panning and zooming.
import { useEffect, useRef, useState } from 'react'
import { Icon } from './ui'

// value -> [r, g, b, a] colour stops for each layer
export const WEATHER_LAYERS = {
  wind: {
    label: 'Wind', unit: 'kt', field: 'wind_kt',
    stops: [[0, [98, 113, 183]], [5, [57, 97, 159]], [10, [74, 148, 169]], [15, [77, 141, 123]], [20, [83, 165, 83]],
      [25, [53, 159, 53]], [30, [167, 157, 81]], [35, [159, 127, 58]], [40, [161, 108, 92]], [50, [129, 58, 78]],
      [60, [175, 80, 136]], [80, [117, 74, 147]]],
  },
  rain: {
    label: 'Rain 24 h', unit: 'mm', field: 'rain_24h_mm',
    stops: [[0, [255, 255, 255, 0]], [1, [150, 200, 255, 90]], [5, [30, 144, 255]], [15, [0, 200, 83]], [30, [255, 214, 0]],
      [60, [255, 120, 0]], [100, [220, 0, 0]], [200, [160, 0, 160]]],
  },
  gust: {
    label: 'Gusts', unit: 'kt', field: 'gust_kt',
    stops: [[0, [98, 113, 183]], [10, [74, 148, 169]], [20, [83, 165, 83]], [30, [167, 157, 81]], [40, [161, 108, 92]],
      [55, [129, 58, 78]], [70, [175, 80, 136]], [90, [117, 74, 147]]],
  },
  pressure: {
    label: 'Pressure', unit: 'hPa', field: 'pressure_hpa',
    stops: [[990, [128, 0, 128]], [1000, [65, 105, 225]], [1006, [100, 180, 220]], [1010, [150, 210, 150]],
      [1013, [240, 230, 140]], [1018, [240, 160, 80]], [1025, [200, 80, 60]]],
  },
}
const HEAT_ALPHA = 125 // of 255
const PARTICLE_SPEED = 0.07 // px per frame per knot
const MAX_AGE = 90 // frames

function colorAt(stops, v) {
  if (v === null || Number.isNaN(v)) return null
  if (v <= stops[0][0]) return stops[0][1]
  for (let i = 1; i < stops.length; i++) {
    const [x1, c1] = stops[i]
    if (v <= x1) {
      const [x0, c0] = stops[i - 1]
      const t = (v - x0) / (x1 - x0)
      return c1.map((c, k) => (c0[k] ?? 255) + ((c ?? 255) - (c0[k] ?? 255)) * t)
    }
  }
  return stops[stops.length - 1][1]
}

/** Regular-grid sampler: values[row][col], rows south->north, cols west->east. */
export function makeSampler(grid) {
  if (!grid?.points?.length) return null
  const { lat0, lon0, step } = grid
  const rows = Math.round((grid.lat1 - lat0) / step) + 1
  const cols = Math.round((grid.lon1 - lon0) / step) + 1
  const at = {}
  for (const p of grid.points) at[`${Math.round((p.lat - lat0) / step)},${Math.round((p.lon - lon0) / step)}`] = p
  const U = [], V = []
  const cell = (r, c) => at[`${r},${c}`]
  for (let r = 0; r < rows; r++) {
    U.push([]); V.push([])
    for (let c = 0; c < cols; c++) {
      const p = cell(r, c)
      // Meteorological direction = where the wind comes FROM; the vector points the other way.
      const rad = ((p?.wind_dir_deg ?? 0) * Math.PI) / 180
      const s = p?.wind_kt ?? 0
      U[r].push(-s * Math.sin(rad))
      V[r].push(-s * Math.cos(rad))
    }
  }
  const bilinear = (lat, lon, get) => {
    const fr = (lat - lat0) / step
    const fc = (lon - lon0) / step
    if (fr < 0 || fc < 0 || fr > rows - 1 || fc > cols - 1) return null
    const r0 = Math.floor(fr), c0 = Math.floor(fc)
    const r1 = Math.min(r0 + 1, rows - 1), c1 = Math.min(c0 + 1, cols - 1)
    const tr = fr - r0, tc = fc - c0
    const a = get(r0, c0), b = get(r0, c1), c = get(r1, c0), d = get(r1, c1)
    if ([a, b, c, d].some((x) => x === null || x === undefined)) return null
    return (a * (1 - tc) + b * tc) * (1 - tr) + (c * (1 - tc) + d * tc) * tr
  }
  return {
    /** 0 at the grid border, 1 one cell inside it: lets the colour field fade out instead of ending in a hard box. */
    edge: (lat, lon) => {
      const fr = (lat - lat0) / step, fc = (lon - lon0) / step
      return Math.max(0, Math.min(1, fr, fc, rows - 1 - fr, cols - 1 - fc))
    },
    value: (lat, lon, field) => bilinear(lat, lon, (r, c) => cell(r, c)?.[field] ?? null),
    wind: (lat, lon) => {
      const u = bilinear(lat, lon, (r, c) => U[r][c])
      const v = bilinear(lat, lon, (r, c) => V[r][c])
      return u === null || v === null ? null : [u, v]
    },
  }
}

/**
 * The fine India grid blended into the coarse ring around it: inside India the 3-degree data
 * wins, fading over one cell into the 6-degree data outside, so the field has no hard box.
 */
export function makeBlend(fine, coarse) {
  const f = makeSampler(fine), c = makeSampler(coarse)
  if (!f) return c
  if (!c) return f
  const mix = (a, b, w) => (a === null ? b : b === null ? a : a * w + b * (1 - w))
  return {
    edge: (lat, lon) => Math.max(f.edge(lat, lon), c.edge(lat, lon)),
    value: (lat, lon, field) => mix(f.value(lat, lon, field), c.value(lat, lon, field), f.edge(lat, lon)),
    wind: (lat, lon) => {
      const a = f.wind(lat, lon), b = c.wind(lat, lon), w = f.edge(lat, lon)
      if (!a) return b
      if (!b) return a
      return [a[0] * w + b[0] * (1 - w), a[1] * w + b[1] * (1 - w)]
    },
  }
}

// Screen <-> lon/lat for a north-up web-mercator map (rotation is disabled in MapView).
function projector(map, w, h) {
  const b = map.getBounds()
  const merc = (lat) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360))
  const yN = merc(b.getNorth()), yS = merc(b.getSouth())
  const west = b.getWest(), east = b.getEast()
  return {
    toLonLat: (x, y) => [west + (x / w) * (east - west), (Math.atan(Math.sinh(yN - (y / h) * (yN - yS))) * 180) / Math.PI],
    pxPerDegLon: w / (east - west),
  }
}

export default function WeatherOverlay({ map, grid, outer, layer }) {
  const heatRef = useRef(null)
  const flowRef = useRef(null)
  const state = useRef({ particles: [], sampler: null, dirty: true })

  useEffect(() => {
    state.current.sampler = makeBlend(grid, outer)
    state.current.dirty = true
  }, [grid, outer])

  useEffect(() => {
    if (!map || layer === 'off') return undefined
    const heat = heatRef.current, flow = flowRef.current
    const hctx = heat.getContext('2d'), fctx = flow.getContext('2d')
    const lowres = document.createElement('canvas')
    let raf = 0
    let w = 0, h = 0

    const resize = () => {
      const r = map.getCanvas().getBoundingClientRect()
      w = Math.round(r.width); h = Math.round(r.height)
      for (const c of [heat, flow]) { c.width = w; c.height = h }
      state.current.dirty = true
    }
    const spawn = () => {
      const n = Math.min(Math.round((w * h) / 900), 2200)
      state.current.particles = Array.from({ length: n }, () => ({ x: Math.random() * w, y: Math.random() * h, age: Math.random() * MAX_AGE }))
    }
    const drawHeat = () => {
      const s = state.current.sampler
      hctx.clearRect(0, 0, w, h)
      if (!s) return
      const cfg = WEATHER_LAYERS[layer]
      const P = projector(map, w, h)
      const cw = Math.ceil(w / 6), ch = Math.ceil(h / 6)
      lowres.width = cw; lowres.height = ch
      const lctx = lowres.getContext('2d')
      const img = lctx.createImageData(cw, ch)
      for (let j = 0; j < ch; j++) {
        for (let i = 0; i < cw; i++) {
          const [lon, lat] = P.toLonLat((i + 0.5) * 6, (j + 0.5) * 6)
          const col = colorAt(cfg.stops, s.value(lat, lon, cfg.field))
          const k = (j * cw + i) * 4
          if (!col) { img.data[k + 3] = 0; continue }
          img.data[k] = col[0]; img.data[k + 1] = col[1]; img.data[k + 2] = col[2]
          img.data[k + 3] = (col[3] !== undefined ? Math.min(col[3], HEAT_ALPHA) : HEAT_ALPHA) * s.edge(lat, lon)
        }
      }
      lctx.putImageData(img, 0, 0)
      hctx.imageSmoothingEnabled = true
      hctx.drawImage(lowres, 0, 0, w, h)
    }
    const onMove = () => {
      state.current.dirty = true
      fctx.clearRect(0, 0, w, h)
      spawn()
    }
    const frame = () => {
      raf = requestAnimationFrame(frame)
      const s = state.current.sampler
      if (state.current.dirty) {
        drawHeat()
        state.current.dirty = false
      }
      if (!s) return
      const P = projector(map, w, h)
      // Fade the previous frame so particles leave short trails.
      fctx.globalCompositeOperation = 'destination-in'
      fctx.fillStyle = 'rgba(0, 0, 0, 0.9)'
      fctx.fillRect(0, 0, w, h)
      fctx.globalCompositeOperation = 'source-over'
      fctx.strokeStyle = 'rgba(255, 255, 255, 0.85)'
      fctx.lineWidth = 1.1
      fctx.beginPath()
      for (const p of state.current.particles) {
        const [lon, lat] = P.toLonLat(p.x, p.y)
        const uv = s.wind(lat, lon)
        if (!uv || p.age > MAX_AGE) {
          p.x = Math.random() * w; p.y = Math.random() * h; p.age = 0
          continue
        }
        const nx = p.x + uv[0] * PARTICLE_SPEED
        const ny = p.y - uv[1] * PARTICLE_SPEED
        fctx.moveTo(p.x, p.y)
        fctx.lineTo(nx, ny)
        p.x = nx; p.y = ny; p.age += 1
        if (p.x < 0 || p.y < 0 || p.x > w || p.y > h) p.age = MAX_AGE + 1
      }
      fctx.stroke()
    }

    resize()
    spawn()
    map.on('move', onMove)
    map.on('resize', resize)
    raf = requestAnimationFrame(frame)
    return () => {
      cancelAnimationFrame(raf)
      map.off('move', onMove)
      map.off('resize', resize)
      hctx.clearRect(0, 0, w, h)
      fctx.clearRect(0, 0, w, h)
    }
  }, [map, layer])

  useEffect(() => {
    state.current.dirty = true
  }, [layer])

  if (layer === 'off') return null
  return (
    <>
      <canvas ref={heatRef} className="wx-canvas" />
      <canvas ref={flowRef} className="wx-canvas" />
    </>
  )
}

const ORDER = ['wind', 'rain', 'gust', 'pressure', 'off']
const COMPASS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']

/** Bottom-left layer pills + colour scale + spot readout under the cursor. */
export function WeatherSwitcher({ map, grid, outer, layer, setLayer, status }) {
  const [spot, setSpot] = useState(null)
  useEffect(() => {
    if (!map || layer === 'off') return undefined
    const sampler = makeBlend(grid, outer)
    const onMove = (e) => {
      if (!sampler) return
      const { lat, lng } = e.lngLat
      const f = (k) => sampler.value(lat, lng, k)
      // Direction from the interpolated vector (interpolating degrees breaks across north).
      const uv = sampler.wind(lat, lng)
      const dir = uv ? ((Math.atan2(-uv[0], -uv[1]) * 180) / Math.PI + 360) % 360 : null
      setSpot(f('wind_kt') === null ? null : {
        lat, lon: lng, wind: f('wind_kt'), dir, gust: f('gust_kt'), rain: f('rain_24h_mm'), p: f('pressure_hpa'), t: f('temp_c'),
      })
    }
    const onOut = () => setSpot(null)
    map.on('mousemove', onMove)
    map.getCanvas().addEventListener('mouseleave', onOut)
    return () => {
      map.off('mousemove', onMove)
      map.getCanvas().removeEventListener('mouseleave', onOut)
    }
  }, [map, grid, outer, layer])
  const cfg = WEATHER_LAYERS[layer]
  const first = cfg?.stops[0][0], last = cfg?.stops[cfg.stops.length - 1][0]
  const gradient = cfg && `linear-gradient(90deg, ${cfg.stops.map(([v, c]) => `rgba(${c[0]},${c[1]},${c[2]},${(c[3] ?? 255) / 255}) ${((v - first) / (last - first)) * 100}%`).join(', ')})`
  return (
    <div className="float wx-switch">
      <div className="wx-pills" role="group" aria-label="Weather layer">
        {ORDER.map((k) => (
          <button key={k} className={layer === k ? 'on' : ''} onClick={() => setLayer(k)}>
            {k === 'off' ? 'Off' : `${WEATHER_LAYERS[k].label}`}
          </button>
        ))}
      </div>
      {cfg && (
        <div className="wx-scale">
          <div className="wx-bar" style={{ background: gradient }} />
          <div className="wx-ticks num"><span>{first}</span><span>{Math.round((first + last) / 2)}</span><span>{last} {cfg.unit}</span></div>
        </div>
      )}
      {cfg && (
        <div className="wx-spot num">
          {spot ? (
            <>
              <b>{Math.abs(spot.lat).toFixed(1)}°{spot.lat >= 0 ? 'N' : 'S'} {spot.lon.toFixed(1)}°E</b>
              <span><Icon name="wind" size={12} /> {Math.round(spot.wind)} kt {spot.dir !== null ? `from ${COMPASS[Math.round(spot.dir / 45) % 8]}` : ''}</span>
              <span>gust {Math.round(spot.gust ?? 0)} kt</span>
              <span><Icon name="rain" size={12} /> {Math.round(spot.rain ?? 0)} mm/24 h</span>
              <span>{Math.round(spot.p ?? 0)} hPa · {Math.round(spot.t ?? 0)}°C</span>
            </>
          ) : <span className="muted">Hover the map for spot weather · {status}</span>}
        </div>
      )}
    </div>
  )
}
