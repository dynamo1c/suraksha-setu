package org.surakshasetu.app.map

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import androidx.annotation.DrawableRes
import androidx.core.content.ContextCompat
import androidx.core.graphics.drawable.DrawableCompat
import org.maplibre.android.maps.Style
import org.surakshasetu.app.R
import org.surakshasetu.app.ui.theme.MapColors

/**
 * Map icons, drawn at runtime from the small vector glyphs in res/drawable (map_*.xml): a filled
 * circle (or a white circle for hospitals) with a white halo and the glyph on top. No PNG assets.
 * Colours follow ui/theme/Theme.kt MapColors. Sizes in dp: shelter 22 (mine 30 with a ring),
 * hospital 16, gauge 18, report 20, road block 20. Shelter kinds (data/Models.shelterIcon): official
 * open = green house, official standby = white disc + green ring + green house, building opened for
 * the day = green house with a thin white inner ring, relief camp = green tent.
 */
object MapIcons {
    const val PREFIX = "ss-"

    /** Icon id -> how to draw it. */
    private data class Spec(@DrawableRes val glyph: Int, val fill: Int, val glyphColor: Int, val sizeDp: Int, val ring: Int? = null,
                            val innerRing: Boolean = false)

    private fun specs(dark: Boolean): Map<String, Spec> {
        val danger = if (dark) MapColors.DANGER_DARK else MapColors.DANGER
        val warn = if (dark) MapColors.WARNING_DARK else MapColors.WARNING
        val safe = if (dark) MapColors.SAFE_DARK else MapColors.SAFE
        val white = 0xFFFFFFFF.toInt()
        return mapOf(
            "shelter" to Spec(R.drawable.map_house, safe, white, 22),
            "shelter_mine" to Spec(R.drawable.map_house, safe, white, 30, ring = if (dark) MapColors.YOU_DARK else MapColors.YOU),
            "shelter_standby" to Spec(R.drawable.map_house, white, safe, 20, ring = safe),
            "shelter_building" to Spec(R.drawable.map_house, safe, white, 22, innerRing = true),
            "shelter_mine_building" to Spec(R.drawable.map_house, safe, white, 30, ring = if (dark) MapColors.YOU_DARK else MapColors.YOU, innerRing = true),
            "shelter_camp" to Spec(R.drawable.map_tent, safe, white, 22),
            "shelter_mine_camp" to Spec(R.drawable.map_tent, safe, white, 30, ring = if (dark) MapColors.YOU_DARK else MapColors.YOU),
            "hospital" to Spec(R.drawable.map_cross, white, MapColors.HOSPITAL_CROSS, 16),
            "gauge_NORMAL" to Spec(R.drawable.map_drop, MapColors.WATER, white, 18),
            "gauge_WARNING" to Spec(R.drawable.map_drop, MapColors.WATER, white, 18, ring = warn),
            "gauge_DANGER" to Spec(R.drawable.map_drop, MapColors.WATER, white, 18, ring = danger),
            "gauge_EXTREME_DANGER" to Spec(R.drawable.map_drop, MapColors.WATER, white, 18, ring = danger),
            "report" to Spec(R.drawable.map_warning, warn, white, 20),
            "sensor" to Spec(R.drawable.map_drop, warn, white, 18),
            "road_flooded" to Spec(R.drawable.map_flood, warn, white, 20),
            "road_blocked" to Spec(R.drawable.map_block, danger, white, 20),
            "road_landslide" to Spec(R.drawable.map_landslide, danger, white, 20),
            "road_tree" to Spec(R.drawable.map_tree, danger, white, 20),
            "road_risky" to Spec(R.drawable.map_warning, warn, white, 18),
            "home" to Spec(R.drawable.map_house, MapColors.HOME, white, 18),
            "cyclone" to Spec(R.drawable.map_warning, danger, white, 22),
            // Rescue team app: people to rescue (red = SOS danger), amber when their last fix is old
            "person" to Spec(R.drawable.map_person, danger, white, 26),
            "person_stale" to Spec(R.drawable.map_person, warn, white, 24),
        )
    }

    /** Glyph drawable for a legend row (same as on the map). */
    @DrawableRes fun glyph(id: String): Int = specs(false)[id]?.glyph ?: R.drawable.map_house

    fun fill(id: String, dark: Boolean): Int = specs(dark)[id]?.fill ?: MapColors.NEUTRAL
    fun glyphColor(id: String): Int = specs(false)[id]?.glyphColor ?: 0xFFFFFFFF.toInt()

    /** Adds every icon to the style (call after each style load). */
    fun addAll(ctx: Context, style: Style, dark: Boolean) {
        val d = ctx.resources.displayMetrics.density
        // "ss-" prefix: the basemap's own sprite already has icons called "shelter", "hospital" ... and would win.
        specs(dark).forEach { (id, s) -> style.addImage(PREFIX + id, draw(ctx, s, d, dark)) }
    }

    private fun draw(ctx: Context, s: Spec, density: Float, dark: Boolean): Bitmap {
        val halo = 2f * density
        val ringW = if (s.ring != null) 3f * density else 0f
        val size = (s.sizeDp * density + 2 * (halo + ringW)).toInt()
        val bmp = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val cx = size / 2f
        val p = Paint(Paint.ANTI_ALIAS_FLAG)
        // Halo: white on the light map, a lighter grey on the dark map so icons read on black.
        p.color = if (dark) 0xFFE2E8F0.toInt() else 0xFFFFFFFF.toInt()
        c.drawCircle(cx, cx, cx, p)
        if (s.ring != null) { p.color = s.ring; c.drawCircle(cx, cx, cx - halo, p) }
        p.color = s.fill
        c.drawCircle(cx, cx, cx - halo - ringW, p)
        if (s.innerRing) {                            // opened building: thin white ring inside the disc
            p.style = Paint.Style.STROKE; p.strokeWidth = 1.2f * density; p.color = 0xFFFFFFFF.toInt()
            c.drawCircle(cx, cx, cx - halo - ringW - 2.2f * density, p); p.style = Paint.Style.FILL
        }
        if (s.fill == 0xFFFFFFFF.toInt() && s.ring == null) {   // white disc (hospital): thin grey edge
            p.style = Paint.Style.STROKE; p.strokeWidth = 1f * density; p.color = 0xFF94A3B8.toInt()
            c.drawCircle(cx, cx, cx - halo - ringW, p); p.style = Paint.Style.FILL
        }
        val g = ContextCompat.getDrawable(ctx, s.glyph)!!.mutate()
        DrawableCompat.setTint(g, s.glyphColor)
        val inner = (cx - halo - ringW) * (if (s.innerRing) 1.05f else 1.25f)
        g.setBounds((cx - inner / 2).toInt(), (cx - inner / 2).toInt(), (cx + inner / 2).toInt(), (cx + inner / 2).toInt())
        g.draw(c)
        return bmp
    }
}
