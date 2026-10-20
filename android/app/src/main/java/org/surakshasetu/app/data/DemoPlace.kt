package org.surakshasetu.app.data

import android.content.Context
import android.location.Location

/**
 * Demo location (Settings → Demo location), for presenting the Chennai (Michaung) demo from anywhere.
 *
 * When a place is chosen, every fix the phone takes is moved there: the first real fix becomes the
 * anchor and later fixes keep their real movement from it (walk 100 m in the hall = 100 m in Velachery).
 * The phone itself does not change; only what the app shows and sends. Off by default; never on in real use.
 */
object DemoPlace {
    data class Place(val key: String, val label: String, val lat: Double, val lon: Double)

    val PLACES = listOf(
        Place("velachery", "Velachery (victim, inside the flood zone)", 12.9745, 80.2205),
        Place("pallikaranai", "Pallikaranai (marsh, worst flooding)", 12.9365, 80.2135),
        Place("guindy", "Guindy (rescue team base)", 13.0105, 80.2135),
    )

    private const val FILE = "demo_place"
    private const val RESET_M = 5_000.0          // carried far from the anchor (left the hall): start again from the place

    fun current(ctx: Context): Place? {
        val key = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getString("key", null) ?: return null
        return PLACES.firstOrNull { it.key == key }
    }

    fun set(ctx: Context, key: String?) {
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit()
            .putString("key", key).remove("a_lat").remove("a_lon").apply()
    }

    /** The position the app should use for a real fix (unchanged when no demo place is set). */
    fun apply(ctx: Context, lat: Double, lon: Double): Pair<Double, Double> {
        val place = current(ctx) ?: return lat to lon
        val sp = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE)
        var aLat = sp.getString("a_lat", null)?.toDoubleOrNull()
        var aLon = sp.getString("a_lon", null)?.toDoubleOrNull()
        if (aLat == null || aLon == null || distanceM(lat, lon, aLat, aLon) > RESET_M) {
            aLat = lat; aLon = lon
            sp.edit().putString("a_lat", lat.toString()).putString("a_lon", lon.toString()).apply()
        }
        return (place.lat + (lat - aLat)) to (place.lon + (lon - aLon))
    }

    fun apply(ctx: Context, loc: Location): Location {
        if (current(ctx) == null) return loc
        val (lat, lon) = apply(ctx, loc.latitude, loc.longitude)
        return Location(loc).apply { latitude = lat; longitude = lon }
    }

    private fun distanceM(a: Double, b: Double, c: Double, d: Double): Double {
        val out = FloatArray(1)
        Location.distanceBetween(a, b, c, d, out)
        return out[0].toDouble()
    }
}
