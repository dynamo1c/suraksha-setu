// Small geometry helpers for the map editors (points are { lat, lon }).

const M = 111320

/** Closed ring around a polyline, `halfWidth` metres each side (mitred corners); same rule as the API. */
export function bufferLine(points, halfWidth) {
  if (points.length < 2) return []
  const lat0 = points[0].lat
  const kx = M * Math.cos((lat0 * Math.PI) / 180)
  const xy = points.map((p) => [p.lon * kx, p.lat * M])
  const normal = (i, j) => {
    const dx = xy[j][0] - xy[i][0], dy = xy[j][1] - xy[i][1]
    const n = Math.hypot(dx, dy) || 1
    return [-dy / n, dx / n]
  }
  const left = [], right = []
  xy.forEach(([x, y], i) => {
    const ns = []
    if (i > 0) ns.push(normal(i - 1, i))
    if (i < xy.length - 1) ns.push(normal(i, i + 1))
    let nx = ns.reduce((a, n) => a + n[0], 0), ny = ns.reduce((a, n) => a + n[1], 0)
    const l = Math.hypot(nx, ny) || 1
    nx /= l; ny /= l
    const d = halfWidth / Math.max(nx * ns[0][0] + ny * ns[0][1], 0.5)
    left.push([x + nx * d, y + ny * d])
    right.push([x - nx * d, y - ny * d])
  })
  return [...left, ...right.reverse()].map(([x, y]) => ({ lat: y / M, lon: x / kx }))
}

/** Douglas-Peucker in metres: freehand strokes become a few dozen editable corners. */
export function simplify(points, tol = 15) {
  if (points.length < 3) return points
  const lat0 = points[0].lat
  const kx = M * Math.cos((lat0 * Math.PI) / 180)
  const P = points.map((p) => [p.lon * kx, p.lat * M])
  const keep = new Array(P.length).fill(false)
  keep[0] = keep[P.length - 1] = true
  const stack = [[0, P.length - 1]]
  while (stack.length) {
    const [a, b] = stack.pop()
    let best = -1, bi = -1
    const [ax, ay] = P[a], [bx, by] = P[b]
    const dx = bx - ax, dy = by - ay, L = Math.hypot(dx, dy) || 1
    for (let i = a + 1; i < b; i++) {
      const d = Math.abs(dy * P[i][0] - dx * P[i][1] + bx * ay - by * ax) / L
      if (d > best) { best = d; bi = i }
    }
    if (best > tol) {
      keep[bi] = true
      stack.push([a, bi], [bi, b])
    }
  }
  return points.filter((_, i) => keep[i])
}

export function areaKm2(points) {
  if (points.length < 3) return 0
  const lat0 = points[0].lat
  const kx = 111.32 * Math.cos((lat0 * Math.PI) / 180)
  const xy = [...points, points[0]].map((p) => [p.lon * kx, p.lat * 111.32])
  let a = 0
  for (let i = 0; i < xy.length - 1; i++) a += xy[i][0] * xy[i + 1][1] - xy[i + 1][0] * xy[i][1]
  return Math.abs(a) / 2
}

export const ringOf = (geojsonPolygon) => {
  const r = geojsonPolygon.coordinates[0].map(([lon, lat]) => ({ lat, lon }))
  return r.length > 1 && r[0].lat === r[r.length - 1].lat && r[0].lon === r[r.length - 1].lon ? r.slice(0, -1) : r
}
