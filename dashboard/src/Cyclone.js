// The storm on the map: a satellite-like cyclone (spiral rain bands, a dense core, an eye once it is
// strong enough) drawn ONCE on a canvas per strength band, then turned by a CSS animation, which the
// browser runs on the GPU: no per-frame JavaScript. Its size is real (km of cloud around the centre),
// it moves smoothly along the track with the replay clock, and it fades out as the map zooms into a
// city, where it would only hide the streets (the eye + label stay).

const images = new Map()

// Cloud radius in km by strength (IMD grades: D / DD 17-33 kt, CS 34-47, SCS 48-63, VSCS 64+).
export const cloudRadiusKm = (kt) => (kt >= 64 ? 330 : kt >= 48 ? 280 : kt >= 34 ? 230 : kt >= 28 ? 180 : 140)

// A small deterministic noise so every reload draws the same storm.
function rng(seed) {
  let s = seed >>> 0
  return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296 }
}

/** PNG data URL of the cyclone seen from above, northern hemisphere (bands curl anticlockwise inward). */
function drawCyclone(kt) {
  const band = kt >= 64 ? 3 : kt >= 48 ? 2 : kt >= 34 ? 1 : 0
  if (images.has(band)) return images.get(band)
  const S = 512, c = S / 2
  const cv = document.createElement('canvas')
  cv.width = cv.height = S
  const g = cv.getContext('2d')
  const rand = rng(1203 + band)

  // 1. soft haze of the whole circulation
  const haze = g.createRadialGradient(c, c, 0, c, c, c)
  haze.addColorStop(0, 'rgba(226,232,240,0.55)')
  haze.addColorStop(0.5, 'rgba(203,213,225,0.28)')
  haze.addColorStop(1, 'rgba(203,213,225,0)')
  g.fillStyle = haze
  g.fillRect(0, 0, S, S)

  // 2. spiral rain bands: puffs along logarithmic spirals, bigger and denser towards the centre
  // grey-blue shadows under white tops, as in a visible satellite image: reads on a light base map
  g.shadowColor = 'rgba(30,41,59,0.55)'
  g.shadowBlur = 9
  // three main arms (a fourth, thin one for severe storms), each a continuous band of overlapping soft
  // puffs that is wide near the core and thins out along its tail
  const arms = band >= 2 ? 4 : 3
  for (let a = 0; a < arms; a++) {
    const start = (a / arms) * Math.PI * 2 + rand() * 0.4
    const minor = a === 3
    const turns = minor ? 1.1 : 1.75
    for (let i = 0; i < 700; i++) {
      const f = i / 700                                   // 0 = outer tail, 1 = core
      const r = c * (0.96 - 0.8 * Math.pow(f, 0.85))
      const th = start - f * Math.PI * turns              // anticlockwise inward (northern hemisphere)
      const wob = (rand() - 0.5) * c * (0.05 + 0.05 * (1 - f))       // band width, ragged edge
      const x = c + (r + wob) * Math.cos(th), y = c + (r + wob) * Math.sin(th)
      const size = (minor ? 6 : 9) + (minor ? 12 : 26) * f * (0.7 + rand() * 0.6)
      const alpha = (minor ? 0.08 : 0.14) + 0.32 * f * (0.7 + rand() * 0.6)
      const puff = g.createRadialGradient(x, y, 0, x, y, size)
      puff.addColorStop(0, `rgba(255,255,255,${alpha.toFixed(3)})`)
      puff.addColorStop(1, 'rgba(255,255,255,0)')
      g.fillStyle = puff
      g.beginPath(); g.arc(x, y, size, 0, Math.PI * 2); g.fill()
    }
  }
  g.shadowBlur = 0

  // 3. central dense overcast, with a cleared eye for a severe storm
  const core = c * (0.22 + band * 0.03)
  const cdo = g.createRadialGradient(c, c, 0, c, c, core * 1.6)
  cdo.addColorStop(0, 'rgba(255,255,255,0.96)')
  cdo.addColorStop(0.55, 'rgba(248,250,252,0.85)')
  cdo.addColorStop(1, 'rgba(248,250,252,0)')
  g.fillStyle = cdo
  g.beginPath(); g.arc(c, c, core * 1.6, 0, Math.PI * 2); g.fill()
  if (band >= 1) {
    const eye = c * (0.018 + band * 0.012)
    g.globalCompositeOperation = 'destination-out'
    const hole = g.createRadialGradient(c, c, 0, c, c, eye * 2.2)
    hole.addColorStop(0, 'rgba(0,0,0,0.9)')
    hole.addColorStop(0.5, 'rgba(0,0,0,0.55)')
    hole.addColorStop(1, 'rgba(0,0,0,0)')
    g.fillStyle = hole
    g.beginPath(); g.arc(c, c, eye * 2.2, 0, Math.PI * 2); g.fill()
    g.globalCompositeOperation = 'source-over'
    g.strokeStyle = 'rgba(100,116,139,0.35)'                       // eyewall shadow
    g.lineWidth = 2
    g.beginPath(); g.arc(c, c, eye * 1.6, 0, Math.PI * 2); g.stroke()
  }
  const url = cv.toDataURL('image/png')
  images.set(band, url)
  return url
}

/** The storm's position and strength at `nowIso`, interpolated between the track points around it. */
export function stormAt(points, nowIso) {
  if (!points?.length) return null
  const now = new Date(nowIso || Date.now()).getTime()
  const t = points.map((p) => new Date(p.at).getTime())
  if (now <= t[0]) return points[0]
  for (let i = 1; i < points.length; i++) {
    if (now <= t[i]) {
      const f = (now - t[i - 1]) / Math.max(1, t[i] - t[i - 1])
      const a = points[i - 1], b = points[i]
      const mix = (x, y) => (x == null || y == null ? (y ?? x) : x + (y - x) * f)
      return { ...b, lat: mix(a.lat, b.lat), lon: mix(a.lon, b.lon), wind_kt: Math.round(mix(a.wind_kt, b.wind_kt)), grade: f < 0.5 ? a.grade : b.grade }
    }
  }
  return null                                         // after the last point: the storm has dissipated
}

/** A MapLibre marker element for the cyclone; call `place(map, storm)` on move / zoom / new data. */
export function cycloneElement() {
  const el = document.createElement('div')
  el.className = 'cyclone'
  el.innerHTML = '<div class="cyclone-clouds"></div><div class="cyclone-eye"></div><div class="cyclone-label"></div>'
  const clouds = el.firstChild, label = el.lastChild
  let band = -1
  el.place = (map, s) => {
    const kt = s.wind_kt ?? 20
    const b = kt >= 64 ? 3 : kt >= 48 ? 2 : kt >= 34 ? 1 : 0
    if (b !== band) { band = b; clouds.style.backgroundImage = `url(${drawCyclone(kt)})` }
    // metres per pixel at this latitude and zoom (Web Mercator, 512 px tiles)
    const mpp = (40075016.7 * Math.cos((s.lat * Math.PI) / 180)) / (512 * 2 ** map.getZoom())
    const px = Math.min(3000, (2 * cloudRadiusKm(kt) * 1000) / mpp)
    const z = map.getZoom()
    const op = z <= 7 ? 0.92 : z >= 10 ? 0 : 0.92 * (1 - (z - 7) / 3)
    clouds.style.width = clouds.style.height = `${px}px`
    clouds.style.opacity = op.toFixed(2)
    clouds.style.display = op < 0.02 ? 'none' : ''
    // stronger storms turn faster (one turn in 40 s for a depression, 18 s for a very severe storm)
    clouds.style.animationDuration = `${[40, 30, 24, 18][b]}s`
    label.textContent = `${s.grade || (kt >= 34 ? 'CS' : kt >= 28 ? 'DD' : 'D')} · ${kt} kt`
  }
  return el
}
