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
const HEAT_ALPHA = 120 // of 255: coastlines and labels must still read through it
const PARTICLE_SPEED = 0.085 // px per frame per knot
const FADE = 0.94 // share of the previous frame kept: longer = longer trails
// Trails by wind speed (kt): faster wind = brighter, thicker streak. Each is drawn over a soft dark
// edge so it reads on the light basemap as well as on the colour field.
const BINS = [[6, 0.45, 0.9], [14, 0.7, 1.2], [26, 0.9, 1.6], [Infinity, 1, 2.1]] // [upto kt, alpha, width]
// The field comes from a 3-degree (~330 km) grid: it says something about a state, nothing about a
// street. It fades out between these zooms, so city maps (shelters, roads) stay clean.
export const WX_FULL_ZOOM = 7
export const WX_OFF_ZOOM = 9
export const wxStrength = (zoom) => Math.max(0, Math.min(1, (WX_OFF_ZOOM - zoom) / (WX_OFF_ZOOM - WX_FULL_ZOOM)))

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

// 512-step colour lookup per layer: the heat field asks for ~40k colours per redraw.
const LUTS = {}
function lutFor(name) {
  if (LUTS[name]) return LUTS[name]
  const { stops } = WEATHER_LAYERS[name]
  const lo = stops[0][0], hi = stops[stops.length - 1][0], N = 512
  const rgba = new Uint8ClampedArray(N * 4)
  for (let i = 0; i < N; i++) {
    const c = colorAt(stops, lo + ((hi - lo) * i) / (N - 1))
    rgba.set([c[0], c[1], c[2], c[3] ?? 255], i * 4)
  }
  LUTS[name] = { lo, scale: (N - 1) / (hi - lo), N, rgba }
  return LUTS[name]
}

const FIELDS = ['wind_kt', 'gust_kt', 'rain_24h_mm', 'pressure_hpa', 'temp_c']

/** Regular-grid sampler over typed arrays (row-major, rows south->north, cols west->east). */
export function makeSampler(grid) {
  if (!grid?.points?.length) return null
  const { lat0, lon0, step } = grid
  const rows = Math.round((grid.lat1 - lat0) / step) + 1
  const cols = Math.round((grid.lon1 - lon0) / step) + 1
  const n = rows * cols
  const F = Object.fromEntries(FIELDS.map((f) => [f, new Float32Array(n).fill(NaN)]))
  const U = new Float32Array(n).fill(NaN), V = new Float32Array(n).fill(NaN)
  for (const p of grid.points) {
    const r = Math.round((p.lat - lat0) / step), c = Math.round((p.lon - lon0) / step)
    if (r < 0 || c < 0 || r >= rows || c >= cols) continue
    const k = r * cols + c
    for (const f of FIELDS) if (p[f] !== null && p[f] !== undefined) F[f][k] = p[f]
    // Meteorological direction = where the wind comes FROM; the vector points the other way.
    const rad = ((p.wind_dir_deg ?? 0) * Math.PI) / 180
    const s = p.wind_kt ?? 0
    U[k] = -s * Math.sin(rad)
    V[k] = -s * Math.cos(rad)
  }
  const bilinear = (A, lat, lon) => {
    const fr = (lat - lat0) / step, fc = (lon - lon0) / step
    if (fr < 0 || fc < 0 || fr > rows - 1 || fc > cols - 1) return null
    const r0 = Math.floor(fr), c0 = Math.floor(fc)
    const r1 = r0 + 1 < rows ? r0 + 1 : r0, c1 = c0 + 1 < cols ? c0 + 1 : c0
    const tr = fr - r0, tc = fc - c0
    const a = A[r0 * cols + c0], b = A[r0 * cols + c1], c = A[r1 * cols + c0], d = A[r1 * cols + c1]
    const v = (a * (1 - tc) + b * tc) * (1 - tr) + (c * (1 - tc) + d * tc) * tr
    return Number.isNaN(v) ? null : v
  }
  return {
    /** 0 at the grid border, 1 one cell inside it: lets the colour field fade out instead of ending in a hard box. */
    edge: (lat, lon) => {
      const fr = (lat - lat0) / step, fc = (lon - lon0) / step
      return Math.max(0, Math.min(1, fr, fc, rows - 1 - fr, cols - 1 - fc))
    },
    value: (lat, lon, field) => (F[field] ? bilinear(F[field], lat, lon) : null),
    wind: (lat, lon) => {
      const u = bilinear(U, lat, lon)
      if (u === null) return null
      const v = bilinear(V, lat, lon)
      return v === null ? null : [u, v]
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
      const w = f.edge(lat, lon)
      if (w >= 1) return f.wind(lat, lon)
      const a = w > 0 ? f.wind(lat, lon) : null, b = c.wind(lat, lon)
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
    lon: (x) => west + (x / w) * (east - west),
    lat: (y) => (Math.atan(Math.sinh(yN - (y / h) * (yN - yS))) * 180) / Math.PI,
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
    const lctx = lowres.getContext('2d')
    let raf = 0
    let w = 0, h = 0, dpr = 1
    let moving = false

    const newParticle = (p = {}) => {
      p.x = Math.random() * w; p.y = Math.random() * h
      p.age = 0; p.life = 50 + Math.random() * 70          // staggered, so trails never respawn in step
      return p
    }
    const spawn = () => {
      const n = Math.min(Math.round((w * h) / 650), 3000)
      state.current.particles = Array.from({ length: n }, () => {
        const p = newParticle()
        p.age = Math.random() * p.life
        return p
      })
    }
    const resize = () => {
      const r = map.getCanvas().getBoundingClientRect()
      w = Math.round(r.width); h = Math.round(r.height)
      dpr = Math.min(window.devicePixelRatio || 1, 2)      // crisp trails on HiDPI, capped for speed
      for (const c of [heat, flow]) {
        c.width = Math.round(w * dpr); c.height = Math.round(h * dpr)
        c.style.width = `${w}px`; c.style.height = `${h}px`
      }
      fctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      state.current.dirty = true
      spawn()
    }
    const drawHeat = () => {
      const s = state.current.sampler
      hctx.setTransform(1, 0, 0, 1, 0, 0)
      hctx.clearRect(0, 0, heat.width, heat.height)
      const k0 = wxStrength(map.getZoom())
      if (!s || k0 === 0) return
      const cfg = WEATHER_LAYERS[layer]
      const lut = lutFor(layer)
      const P = projector(map, w, h)
      const STEP = 5
      const cw = Math.ceil(w / STEP), ch = Math.ceil(h / STEP)
      if (lowres.width !== cw || lowres.height !== ch) { lowres.width = cw; lowres.height = ch }
      const img = lctx.createImageData(cw, ch)
      const lons = Array.from({ length: cw }, (_, i) => P.lon((i + 0.5) * STEP))
      for (let j = 0; j < ch; j++) {
        const lat = P.lat((j + 0.5) * STEP)
        for (let i = 0; i < cw; i++) {
          const lon = lons[i]
          const k = (j * cw + i) * 4
          const v = s.value(lat, lon, cfg.field)
          if (v === null) continue
          const q = Math.max(0, Math.min(lut.N - 1, Math.round((v - lut.lo) * lut.scale))) * 4
          img.data[k] = lut.rgba[q]; img.data[k + 1] = lut.rgba[q + 1]; img.data[k + 2] = lut.rgba[q + 2]
          img.data[k + 3] = Math.min(lut.rgba[q + 3], HEAT_ALPHA) * s.edge(lat, lon) * k0
        }
      }
      lctx.putImageData(img, 0, 0)
      hctx.imageSmoothingEnabled = true
      hctx.imageSmoothingQuality = 'high'
      hctx.drawImage(lowres, 0, 0, heat.width, heat.height)
    }
    // While the map moves, the colour field follows every frame and the trails pause (they would
    // smear across the pan); they restart from fresh positions once it stops.
    const onMoveStart = () => {
      moving = true
      fctx.clearRect(0, 0, w, h)
    }
    const onMove = () => { state.current.dirty = true }
    const onMoveEnd = () => {
      moving = false
      state.current.dirty = true
      spawn()
    }
    const paths = BINS.map(() => new Path2D())
    const frame = () => {
      raf = requestAnimationFrame(frame)
      const s = state.current.sampler
      if (state.current.dirty) {
        drawHeat()
        state.current.dirty = false
      }
      if (!s || moving) return
      const k0 = wxStrength(map.getZoom())
      if (k0 === 0) { fctx.clearRect(0, 0, w, h); return }
      const P = projector(map, w, h)
      // Fade the previous frame so particles leave trails.
      fctx.globalCompositeOperation = 'destination-in'
      fctx.fillStyle = `rgba(0, 0, 0, ${FADE})`
      fctx.fillRect(0, 0, w, h)
      fctx.globalCompositeOperation = 'source-over'
      for (let b = 0; b < paths.length; b++) paths[b] = new Path2D()
      for (const p of state.current.particles) {
        const uv = p.age <= p.life ? s.wind(P.lat(p.y), P.lon(p.x)) : null
        if (!uv) { newParticle(p); continue }
        const nx = p.x + uv[0] * PARTICLE_SPEED
        const ny = p.y - uv[1] * PARTICLE_SPEED
        const kt = Math.hypot(uv[0], uv[1])
        let b = 0
        while (kt > BINS[b][0]) b++
        paths[b].moveTo(p.x, p.y)
        paths[b].lineTo(nx, ny)
        p.x = nx; p.y = ny; p.age += 1
        if (p.x < 0 || p.y < 0 || p.x > w || p.y > h) p.age = p.life + 1
      }
      fctx.lineCap = 'round'
      for (let b = 0; b < paths.length; b++) {
        const [, a, lw] = BINS[b]
        fctx.strokeStyle = `rgba(15, 23, 42, ${a * 0.35 * k0})`
        fctx.lineWidth = lw + 1.4
        fctx.stroke(paths[b])
        fctx.strokeStyle = `rgba(255, 255, 255, ${a * k0})`
        fctx.lineWidth = lw
        fctx.stroke(paths[b])
      }
    }

    resize()
    map.on('movestart', onMoveStart)
    map.on('move', onMove)
    map.on('moveend', onMoveEnd)
    map.on('resize', resize)
    raf = requestAnimationFrame(frame)
    return () => {
      cancelAnimationFrame(raf)
      map.off('movestart', onMoveStart)
      map.off('move', onMove)
      map.off('moveend', onMoveEnd)
      map.off('resize', resize)
      hctx.setTransform(1, 0, 0, 1, 0, 0)
      hctx.clearRect(0, 0, heat.width, heat.height)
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
  const [zoomedIn, setZoomedIn] = useState(false)
  useEffect(() => {
    if (!map) return undefined
    const on = () => setZoomedIn(map.getZoom() >= WX_OFF_ZOOM)
    on()
    map.on('zoomend', on)
    return () => map.off('zoomend', on)
  }, [map])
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
              <span><Icon name="wind" size={12} /> {Math.round(spot.wind)} kt ({Math.round(spot.wind * 1.852)} km/h) {spot.dir !== null ? `from ${COMPASS[Math.round(spot.dir / 45) % 8]}` : ''}</span>
              <span>gust {Math.round(spot.gust ?? 0)} kt</span>
              <span><Icon name="rain" size={12} /> {Math.round(spot.rain ?? 0)} mm/24 h</span>
              <span>{Math.round(spot.p ?? 0)} hPa · {Math.round(spot.t ?? 0)}°C</span>
            </>
          ) : <span className="muted">{zoomedIn ? 'Zoom out to see the weather field (it is a state-scale grid)' : 'Hover the map for spot weather'} · {status}</span>}
        </div>
      )}
    </div>
  )
}
