package org.surakshasetu.app.map

import android.graphics.Bitmap
import android.graphics.Color
import org.json.JSONObject
import kotlin.math.atan
import kotlin.math.floor
import kotlin.math.ln
import kotlin.math.sinh
import kotlin.math.tan
import kotlin.math.roundToInt

/**
 * Turns the live weather grid (GET /api/live/overview: "grid" {lat0, lat1, lon0, lon1, step, points})
 * into a coloured image laid over the map, like the dashboard's heat field. Bilinear between grid
 * points; the colour scale is per variable.
 */
object WeatherField {
    enum class Var(val key: String, val label: String, val unit: String, val stops: List<Pair<Double, Long>>) {
        WIND("wind_kt", "Wind", "kt", listOf(0.0 to 0x00A5F3FCL, 8.0 to 0x6667E8F9L, 17.0 to 0x9922C55EL, 27.0 to 0xB3FACC15L,
            34.0 to 0xCCF97316L, 48.0 to 0xDDDC2626L, 64.0 to 0xEE7E22CEL)),
        RAIN("rain_24h_mm", "Rain 24 h", "mm", listOf(0.0 to 0x00BFDBFEL, 2.5 to 0x5593C5FDL, 15.0 to 0x993B82F6L, 64.0 to 0xBB1D4ED8L,
            115.0 to 0xCC7C3AEDL, 204.0 to 0xDDC026D3L)),
        HUMIDITY("humidity_pct", "Humidity", "%", listOf(20.0 to 0x66FDE68AL, 50.0 to 0x6686EFACL, 75.0 to 0x8838BDF8L, 100.0 to 0xAA1D4ED8L)),
        TEMP("temp_c", "Temperature", "°C", listOf(10.0 to 0x8860A5FAL, 22.0 to 0x6686EFACL, 30.0 to 0x88FACC15L, 38.0 to 0xAAF97316L, 45.0 to 0xCCDC2626L)),
    }

    /**
     * null when the overview has no usable grid (no data yet, or the variable is missing everywhere).
     * Rows are spaced evenly in Web Mercator, because MapLibre stretches an image linearly in that
     * projection (rows even in latitude put the field ~1 degree off over India). Points flagged
     * outside the India watch area ("india": false: Tibet, far sea) fade out, so the field shows the
     * country instead of a hard rectangle.
     */
    fun render(overview: JSONObject, v: Var, size: Int = 360): MapImage? {
        val g = overview.optJSONObject("grid") ?: return null
        val lat0 = g.optDouble("lat0"); val lat1 = g.optDouble("lat1")
        val lon0 = g.optDouble("lon0"); val lon1 = g.optDouble("lon1"); val step = g.optDouble("step")
        val pts = g.optJSONArray("points") ?: return null
        if (step.isNaN() || step <= 0) return null
        val nLat = ((lat1 - lat0) / step).roundToInt() + 1
        val nLon = ((lon1 - lon0) / step).roundToInt() + 1
        val grid = Array(nLat) { DoubleArray(nLon) { Double.NaN } }
        val mask = Array(nLat) { DoubleArray(nLon) { 0.0 } }
        var any = false
        for (i in 0 until pts.length()) {
            val p = pts.getJSONObject(i)
            val r = ((p.getDouble("lat") - lat0) / step).roundToInt(); val c = ((p.getDouble("lon") - lon0) / step).roundToInt()
            if (r !in 0 until nLat || c !in 0 until nLon) continue
            mask[r][c] = if (p.optBoolean("india", true)) 1.0 else 0.0
            val x = p.optDouble(v.key)
            if (!x.isNaN()) { grid[r][c] = x; any = true }
        }
        if (!any) return null
        val yN = merc(lat1); val yS = merc(lat0)
        val w = size; val h = (size * (yN - yS) / Math.toRadians(lon1 - lon0)).roundToInt().coerceAtLeast(16)
        val px = IntArray(w * h)
        for (y in 0 until h) {
            val lat = Math.toDegrees(atan(sinh(yN - (yN - yS) * (y + 0.5) / h)))
            for (x in 0 until w) {
                val lon = lon0 + (lon1 - lon0) * (x + 0.5) / w
                val fr = (lat - lat0) / step; val fc = (lon - lon0) / step
                val value = sample(grid, fr, fc)
                val m = sample(mask, fr, fc)
                px[y * w + x] = if (value.isNaN() || m.isNaN() || m <= 0.02) Color.TRANSPARENT else {
                    val c = colorFor(v, value)
                    Color.argb((Color.alpha(c) * m.coerceIn(0.0, 1.0)).roundToInt(), Color.red(c), Color.green(c), Color.blue(c))
                }
            }
        }
        val bmp = Bitmap.createBitmap(px, w, h, Bitmap.Config.ARGB_8888)
        return MapImage(bmp, lon0, lat0, lon1, lat1)
    }

    private fun merc(lat: Double) = ln(tan(Math.PI / 4 + Math.toRadians(lat) / 2))

    /** Value at the phone's place (for the legend readout). */
    fun valueAt(overview: JSONObject, v: Var, lat: Double, lon: Double): Double? {
        val g = overview.optJSONObject("grid") ?: return null
        val pts = g.optJSONArray("points") ?: return null
        var best: JSONObject? = null; var bd = Double.MAX_VALUE
        for (i in 0 until pts.length()) {
            val p = pts.getJSONObject(i)
            val d = (p.getDouble("lat") - lat).let { it * it } + (p.getDouble("lon") - lon).let { it * it }
            if (d < bd) { bd = d; best = p }
        }
        return best?.optDouble(v.key)?.takeIf { !it.isNaN() }
    }

    private fun sample(g: Array<DoubleArray>, r: Double, c: Double): Double {
        val r0 = floor(r).toInt(); val c0 = floor(c).toInt()
        if (r0 < 0 || c0 < 0 || r0 >= g.size - 1 || c0 >= g[0].size - 1) return Double.NaN
        val fr = r - r0; val fc = c - c0
        val v00 = g[r0][c0]; val v01 = g[r0][c0 + 1]; val v10 = g[r0 + 1][c0]; val v11 = g[r0 + 1][c0 + 1]
        // Missing corners (sea points without data): average what is there.
        val ws = doubleArrayOf((1 - fr) * (1 - fc), (1 - fr) * fc, fr * (1 - fc), fr * fc)
        val vs = doubleArrayOf(v00, v01, v10, v11)
        var s = 0.0; var wsum = 0.0
        for (i in 0..3) if (!vs[i].isNaN()) { s += vs[i] * ws[i]; wsum += ws[i] }
        return if (wsum < 0.25) Double.NaN else s / wsum
    }

    fun colorFor(v: Var, x: Double): Int {
        val st = v.stops.map { it.first to it.second.toInt() }
        if (x <= st.first().first) return st.first().second
        if (x >= st.last().first) return st.last().second
        for (i in 0 until st.size - 1) {
            val (a, ca) = st[i]; val (b, cb) = st[i + 1]
            if (x <= b) {
                val t = ((x - a) / (b - a)).toFloat()
                return Color.argb(
                    lerp(Color.alpha(ca), Color.alpha(cb), t), lerp(Color.red(ca), Color.red(cb), t),
                    lerp(Color.green(ca), Color.green(cb), t), lerp(Color.blue(ca), Color.blue(cb), t))
            }
        }
        return st.last().second
    }

    private fun lerp(a: Int, b: Int, t: Float) = (a + (b - a) * t).roundToInt()
}
