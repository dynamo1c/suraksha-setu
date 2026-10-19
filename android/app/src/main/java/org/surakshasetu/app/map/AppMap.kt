package org.surakshasetu.app.map

import android.content.Context
import android.graphics.Bitmap
import android.graphics.PointF
import android.os.Bundle
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import org.json.JSONArray
import org.json.JSONObject
import org.maplibre.android.camera.CameraUpdateFactory
import org.maplibre.android.geometry.LatLng
import org.maplibre.android.geometry.LatLngBounds
import org.maplibre.android.geometry.LatLngQuad
import org.maplibre.android.maps.MapLibreMap
import org.maplibre.android.maps.MapView
import org.maplibre.android.maps.Style
import org.maplibre.android.style.expressions.Expression.get
import org.maplibre.android.style.expressions.Expression.literal
import org.maplibre.android.style.expressions.Expression.match
import org.maplibre.android.style.expressions.Expression.color
import org.maplibre.android.style.expressions.Expression.stop
import org.maplibre.android.style.expressions.Expression.interpolate
import org.maplibre.android.style.expressions.Expression.linear
import org.maplibre.android.style.expressions.Expression.zoom
import org.maplibre.android.style.layers.CircleLayer
import org.maplibre.android.style.layers.FillExtrusionLayer
import org.maplibre.android.style.layers.FillLayer
import org.maplibre.android.style.layers.LineLayer
import org.maplibre.android.style.layers.Property
import org.maplibre.android.style.layers.PropertyFactory.circleColor
import org.maplibre.android.style.layers.PropertyFactory.circleRadius
import org.maplibre.android.style.layers.PropertyFactory.circleStrokeColor
import org.maplibre.android.style.layers.PropertyFactory.circleStrokeWidth
import org.maplibre.android.style.layers.PropertyFactory.fillColor
import org.maplibre.android.style.layers.PropertyFactory.fillOpacity
import org.maplibre.android.style.layers.PropertyFactory.iconAllowOverlap
import org.maplibre.android.style.layers.PropertyFactory.iconIgnorePlacement
import org.maplibre.android.style.layers.PropertyFactory.iconImage
import org.maplibre.android.style.layers.PropertyFactory.lineCap
import org.maplibre.android.style.layers.PropertyFactory.lineColor
import org.maplibre.android.style.layers.PropertyFactory.lineDasharray
import org.maplibre.android.style.layers.PropertyFactory.lineJoin
import org.maplibre.android.style.layers.PropertyFactory.lineOpacity
import org.maplibre.android.style.layers.PropertyFactory.lineWidth
import org.maplibre.android.style.layers.PropertyFactory.rasterOpacity
import org.maplibre.android.style.layers.PropertyFactory.textAllowOverlap
import org.maplibre.android.style.layers.PropertyFactory.textAnchor
import org.maplibre.android.style.layers.PropertyFactory.textColor
import org.maplibre.android.style.layers.PropertyFactory.textField
import org.maplibre.android.style.layers.PropertyFactory.textFont
import org.maplibre.android.style.layers.PropertyFactory.textHaloColor
import org.maplibre.android.style.layers.PropertyFactory.textHaloWidth
import org.maplibre.android.style.layers.PropertyFactory.textOffset
import org.maplibre.android.style.layers.PropertyFactory.textMaxWidth
import org.surakshasetu.app.data.shortLabel
import org.maplibre.android.style.layers.PropertyFactory.textOptional
import org.maplibre.android.style.layers.PropertyFactory.textSize
import org.maplibre.android.style.layers.RasterLayer
import org.maplibre.android.style.layers.SymbolLayer
import org.maplibre.android.style.sources.GeoJsonSource
import org.maplibre.android.style.sources.ImageSource
import org.surakshasetu.app.ui.theme.MapColors

// ---------- what the map shows ----------

/**
 * A point on the map. [kind] picks the icon (map/MapIcons.kt): shelter* (data/Models.shelterIcon), hospital, gauge,
 * report, sensor, cyclone, home, me. [level] colours a gauge's ring (NORMAL / WARNING / DANGER).
 */
data class MapPoint(
    val kind: String, val lat: Double, val lon: Double, val title: String,
    val subtitle: String = "", val level: String? = null, val id: String = "",
)

/** A hazard zone ring ([lon, lat] points) with severity 0..1. */
data class MapZone(val ring: List<DoubleArray>, val severity: Double, val title: String, val kind: String)

/** A blocked / flooded / risky road, as a line or (old circle blocks) a ring. [cause] picks the icon. */
data class MapRoad(val points: List<DoubleArray>, val status: String, val title: String, val closed: Boolean, val cause: String? = null)

/** A colour image laid over the map (weather field). */
class MapImage(val bitmap: Bitmap, val west: Double, val south: Double, val east: Double, val north: Double)

data class MapContent(
    val points: List<MapPoint> = emptyList(),
    val zones: List<MapZone> = emptyList(),
    val roads: List<MapRoad> = emptyList(),
    val route: List<DoubleArray> = emptyList(),
    val oldRoute: List<DoubleArray> = emptyList(),       // the route before a reroute, shown faded for a few seconds
    val emergencyZone: List<DoubleArray> = emptyList(),
    val image: MapImage? = null,
)

/**
 * Where the camera should go. A new [key] moves it; the same key leaves the user's panning alone.
 * Paddings keep the framed points clear of overlays (status strip on top, bottom sheet below).
 */
data class MapFocus(val key: String, val points: List<DoubleArray>, val zoom: Double = 13.0, val padTopDp: Int = 60, val padBottomDp: Int = 60)

/** What was tapped (shown by the screen as a card). */
data class MapTap(val title: String, val subtitle: String, val kind: String, val level: String?, val id: String)

object MapStyles {
    /** OpenFreeMap: free vector tiles, no key, can be cached for offline use. */
    const val LIGHT = "https://tiles.openfreemap.org/styles/positron"
    const val DARK = "https://tiles.openfreemap.org/styles/dark"
    private const val BLANK_LIGHT = """{"version":8,"glyphs":"https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf","sources":{},"layers":[{"id":"bg","type":"background","paint":{"background-color":"#eef2f6"}}]}"""
    private const val BLANK_DARK = """{"version":8,"glyphs":"https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf","sources":{},"layers":[{"id":"bg","type":"background","paint":{"background-color":"#0b1220"}}]}"""
    fun blank(dark: Boolean) = if (dark) BLANK_DARK else BLANK_LIGHT
}

/**
 * MapLibre map with Suraksha layers on top of a light (normal mode) or dark (emergency mode)
 * OpenFreeMap style. Points are icons (map/MapIcons.kt) following the colour rules in ui/theme/Theme.kt
 * (red = danger, amber = warning, green = shelter, blue = you). 3D buildings are removed. If even the
 * style cannot load (no network, nothing cached), it falls back to a plain background so zones, roads,
 * shelters and the route still draw.
 *
 * Emulator note: the hardware-GPU AVD (gfxstream) leaves black patches on any MapLibre map; run the
 * AVD with "-gpu swiftshader_indirect" (AVD Suraksha_SW) to judge the map. Real phones are not affected.
 */
@Composable
fun AppMap(
    content: MapContent,
    dark: Boolean,
    focus: MapFocus?,
    modifier: Modifier = Modifier,
    styleUrl: String = if (dark) MapStyles.DARK else MapStyles.LIGHT,
    onTap: (MapTap?) -> Unit = {},
) {
    val ctx = LocalContext.current
    val h = remember { MapHolder(ctx.applicationContext) }
    val tap = rememberUpdatedState(onTap)
    val mapView = remember {
        MapView(ctx).apply {
            onCreate(Bundle())
            h.density = resources.displayMetrics.density
            getMapAsync { map ->
                h.map = map
                map.uiSettings.isRotateGesturesEnabled = false
                map.uiSettings.isTiltGesturesEnabled = false
                map.uiSettings.isAttributionEnabled = true
                map.uiSettings.isLogoEnabled = false
                map.addOnMapClickListener { ll ->
                    tap.value(h.query(map, map.projection.toScreenLocation(ll)))
                    true
                }
                h.loadStyle(styleUrl, dark)
            }
            addOnDidFailLoadingMapListener {
                if (!h.fellBack) { h.fellBack = true; h.loadBlank() }
            }
        }
    }

    val owner = LocalLifecycleOwner.current
    DisposableEffect(owner) {
        val obs = LifecycleEventObserver { _, e ->
            when (e) {
                Lifecycle.Event.ON_START -> mapView.onStart()
                Lifecycle.Event.ON_RESUME -> mapView.onResume()
                Lifecycle.Event.ON_PAUSE -> mapView.onPause()
                Lifecycle.Event.ON_STOP -> mapView.onStop()
                else -> {}
            }
        }
        owner.lifecycle.addObserver(obs)
        if (owner.lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)) mapView.onStart()
        if (owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) mapView.onResume()
        onDispose {
            owner.lifecycle.removeObserver(obs)
            mapView.onPause(); mapView.onStop(); mapView.onDestroy()
        }
    }

    LaunchedEffect(styleUrl, dark) { h.loadStyle(styleUrl, dark) }
    LaunchedEffect(content) { h.content = content; h.render() }
    LaunchedEffect(focus) { h.focus = focus; h.applyFocus() }

    AndroidView(factory = { mapView }, modifier = modifier)
}

private class MapHolder(val ctx: Context) {
    var map: MapLibreMap? = null
    var style: Style? = null
    var content: MapContent = MapContent()
    var focus: MapFocus? = null
    var fellBack = false
    var density = 2.5f
    private var loadedUrl: String? = null
    private var dark = false
    private var focused: MapFocus? = null

    fun loadStyle(url: String, dark: Boolean) {
        val m = map ?: return
        if (url == loadedUrl && this.dark == dark && style != null) return
        loadedUrl = url; this.dark = dark; fellBack = false
        style = null
        m.setStyle(Style.Builder().fromUri(url)) { onStyle(it) }
    }

    fun loadBlank() {
        map?.setStyle(Style.Builder().fromJson(MapStyles.blank(dark))) { onStyle(it) }
    }

    private fun onStyle(st: Style) {
        st.layers.filterIsInstance<FillExtrusionLayer>().forEach { st.removeLayer(it) }   // flat map, less GPU work
        MapIcons.addAll(ctx, st, dark)
        addLayers(st, dark)
        style = st
        imageShown = null
        render()
        focused = null
        applyFocus()
    }

    fun render() {
        val st = style ?: return
        val c = content
        (st.getSource(SRC_EZONE) as? GeoJsonSource)?.setGeoJson(polygons(if (c.emergencyZone.size >= 3) listOf(c.emergencyZone to JSONObject()) else emptyList()))
        (st.getSource(SRC_ZONES) as? GeoJsonSource)?.setGeoJson(polygons(c.zones.map {
            it.ring to JSONObject().put("sev", it.severity).put("title", it.title).put("kind", "zone")
                .put("sub", "${it.kind.replaceFirstChar(Char::uppercase)} danger zone · severity ${(it.severity * 100).toInt()} %")
                .put("level", if (it.severity >= 0.6) "SEVERE" else if (it.severity >= 0.4) "HIGH" else "MODERATE")
        }))
        (st.getSource(SRC_ROADS) as? GeoJsonSource)?.setGeoJson(lines(c.roads.map {
            (if (it.closed && it.points.size > 2) it.points + listOf(it.points[0]) else it.points) to
                JSONObject().put("status", it.status).put("title", it.title).put("kind", "road")
                    .put("sub", "Road ${it.status}").put("level", if (it.status == "blocked") "DANGER" else "WARNING")
        }))
        (st.getSource(SRC_ROAD_ICONS) as? GeoJsonSource)?.setGeoJson(points(c.roads.mapNotNull { r ->
            val mid = middle(r.points) ?: return@mapNotNull null
            MapPoint(MapIcons.PREFIX + roadIcon(r), mid[1], mid[0], r.title, "Road ${r.status}", if (r.status == "blocked") "DANGER" else "WARNING")
        }))
        (st.getSource(SRC_ROUTE) as? GeoJsonSource)?.setGeoJson(lines(if (c.route.size >= 2) listOf(c.route to JSONObject()) else emptyList()))
        (st.getSource(SRC_OLD_ROUTE) as? GeoJsonSource)?.setGeoJson(lines(if (c.oldRoute.size >= 2) listOf(c.oldRoute to JSONObject()) else emptyList()))
        (st.getSource(SRC_HOSPITALS) as? GeoJsonSource)?.setGeoJson(points(c.points.filter { it.kind == "hospital" }))
        (st.getSource(SRC_POINTS) as? GeoJsonSource)?.setGeoJson(points(c.points.filter { it.kind != "hospital" && it.kind != "me" }))
        (st.getSource(SRC_ME) as? GeoJsonSource)?.setGeoJson(points(c.points.filter { it.kind == "me" }))
        setImage(st, c.image)
    }

    private fun roadIcon(r: MapRoad) = when {
        r.status == "risky" -> "road_risky"
        r.cause == "landslide" -> "road_landslide"
        r.cause == "tree_fall" || r.cause == "debris" -> "road_tree"
        r.status == "flooded" || r.cause == "flooding" -> "road_flooded"
        else -> "road_blocked"
    }

    private fun middle(pts: List<DoubleArray>): DoubleArray? = when {
        pts.isEmpty() -> null
        pts.size <= 2 -> doubleArrayOf((pts.first()[0] + pts.last()[0]) / 2, (pts.first()[1] + pts.last()[1]) / 2)
        else -> pts[pts.size / 2]
    }

    private var imageShown: MapImage? = null

    private fun setImage(st: Style, img: MapImage?) {
        if (img === imageShown) return
        st.getLayer(LYR_IMAGE)?.let { st.removeLayer(it) }
        st.getSource(SRC_IMAGE)?.let { st.removeSource(it) }
        imageShown = img
        if (img == null) return
        val quad = LatLngQuad(LatLng(img.north, img.west), LatLng(img.north, img.east), LatLng(img.south, img.east), LatLng(img.south, img.west))
        st.addSource(ImageSource(SRC_IMAGE, quad, img.bitmap))
        // Under the basemap's place names (they stay readable) and our layers; a state-scale field
        // fades out by city zoom, where it would only tint every street the same colour.
        val below = st.layers.firstOrNull { it is SymbolLayer && !it.id.startsWith("ss-") }?.id ?: LYR_EZONE_LINE
        st.addLayerBelow(RasterLayer(LYR_IMAGE, SRC_IMAGE).withProperties(rasterOpacity(
            interpolate(linear(), zoom(), stop(4, 0.75f), stop(7, 0.6f), stop(9.5, 0f)))), below)
    }

    /** Moves the camera when the focus key changes, or when only its paddings change (sheet moved). */
    fun applyFocus() {
        val m = map ?: return
        val f = focus ?: return
        val prev = focused
        // Points are arrays (no value equality): the key + paddings decide whether to move.
        if (style == null || (prev != null && prev.key == f.key && prev.padTopDp == f.padTopDp && prev.padBottomDp == f.padBottomDp)) return
        val sameKey = prev?.key == f.key
        focused = f
        val pts = f.points
        val d = density
        if (pts.size >= 2) {
            val b = LatLngBounds.Builder()
            pts.forEach { b.include(LatLng(it[1], it[0])) }
            val upd = CameraUpdateFactory.newLatLngBounds(b.build(), (48 * d).toInt(), (f.padTopDp * d).toInt(),
                (48 * d).toInt(), (f.padBottomDp * d).toInt())
            runCatching { if (sameKey) m.animateCamera(upd, 350) else m.moveCamera(upd) }
        } else if (pts.size == 1) {
            m.moveCamera(CameraUpdateFactory.newLatLngZoom(LatLng(pts[0][1], pts[0][0]), f.zoom))
            val shift = (f.padBottomDp - f.padTopDp) * d / 2
            if (shift > 0) m.scrollBy(0f, -shift)
        }
    }

    fun query(m: MapLibreMap, p: PointF): MapTap? {
        val box = android.graphics.RectF(p.x - 20, p.y - 20, p.x + 20, p.y + 20)
        val f = m.queryRenderedFeatures(box, LYR_POINTS, LYR_ROAD_ICONS, LYR_HOSPITALS, LYR_ROADS, LYR_ZONES_FILL).firstOrNull() ?: return null
        val o = f.properties() ?: return null
        fun s(k: String) = o.get(k)?.takeIf { !it.isJsonNull }?.asString ?: ""
        return MapTap(s("title"), s("sub"), s("kind"), s("level").ifBlank { null }, s("id"))
    }

    companion object {
        const val SRC_EZONE = "ss-ezone"; const val SRC_ZONES = "ss-zones"; const val SRC_ROADS = "ss-roads"
        const val SRC_ROAD_ICONS = "ss-road-icons"; const val SRC_ROUTE = "ss-route"; const val SRC_OLD_ROUTE = "ss-old-route"
        const val SRC_POINTS = "ss-points"; const val SRC_HOSPITALS = "ss-hospitals"; const val SRC_ME = "ss-me"; const val SRC_IMAGE = "ss-image"
        const val LYR_EZONE_LINE = "ss-ezone-line"; const val LYR_ZONES_FILL = "ss-zones-fill"
        const val LYR_ROADS = "ss-roads-line"; const val LYR_ROAD_ICONS = "ss-road-icons"; const val LYR_POINTS = "ss-points"
        const val LYR_HOSPITALS = "ss-hospitals"; const val LYR_IMAGE = "ss-image-layer"

        fun addLayers(st: Style, dark: Boolean) {
            val empty = """{"type":"FeatureCollection","features":[]}"""
            listOf(SRC_EZONE, SRC_ZONES, SRC_ROADS, SRC_ROAD_ICONS, SRC_ROUTE, SRC_OLD_ROUTE, SRC_POINTS, SRC_HOSPITALS, SRC_ME)
                .forEach { st.addSource(GeoJsonSource(it, empty)) }
            val danger = MapColors.hex(if (dark) MapColors.DANGER_DARK else MapColors.DANGER)
            val warn = MapColors.hex(if (dark) MapColors.WARNING_DARK else MapColors.WARNING)
            val you = MapColors.hex(if (dark) MapColors.YOU_DARK else MapColors.YOU)
            // Emergency zone outline (danger = red), dashed
            st.addLayer(LineLayer(LYR_EZONE_LINE, SRC_EZONE).withProperties(
                lineColor(danger), lineWidth(2f), lineDasharray(arrayOf(3f, 2f)), lineOpacity(0.8f)))
            // Hazard zones: red, stronger with severity
            st.addLayer(FillLayer(LYR_ZONES_FILL, SRC_ZONES).withProperties(
                fillColor(danger), fillOpacity(interpolate(linear(), get("sev"), stop(0.0, 0.12f), stop(1.0, if (dark) 0.42f else 0.32f)))))
            st.addLayer(LineLayer("ss-zones-line", SRC_ZONES).withProperties(lineColor(danger), lineWidth(1.5f), lineOpacity(0.9f)))
            // Old route (before a reroute): faded and dashed
            st.addLayer(LineLayer("ss-old-route", SRC_OLD_ROUTE).withProperties(
                lineColor(you), lineWidth(4f), lineOpacity(0.45f), lineDasharray(arrayOf(1.5f, 1.5f)), lineCap(Property.LINE_CAP_ROUND)))
            // Route: casing + blue line
            st.addLayer(LineLayer("ss-route-casing", SRC_ROUTE).withProperties(
                lineColor(if (dark) "#0b1220" else "#ffffff"), lineWidth(10f), lineCap(Property.LINE_CAP_ROUND), lineJoin(Property.LINE_JOIN_ROUND)))
            st.addLayer(LineLayer("ss-route-line", SRC_ROUTE).withProperties(
                lineColor(you), lineWidth(5.5f), lineCap(Property.LINE_CAP_ROUND), lineJoin(Property.LINE_JOIN_ROUND)))
            // Roads: blocked = red, flooded = amber, risky = amber dashed
            st.addLayer(LineLayer(LYR_ROADS, SRC_ROADS).withProperties(
                lineColor(match(get("status"), color(android.graphics.Color.parseColor(danger)),
                    stop("flooded", color(android.graphics.Color.parseColor(warn))), stop("risky", color(android.graphics.Color.parseColor(warn))))),
                lineWidth(6f), lineCap(Property.LINE_CAP_ROUND), lineOpacity(0.9f)))
            // Hospitals: small white disc + blue cross, only from zoom 12 (no sea of icons in the city view)
            st.addLayer(SymbolLayer(LYR_HOSPITALS, SRC_HOSPITALS).withProperties(
                iconImage(MapIcons.PREFIX + "hospital"), iconAllowOverlap(false), iconIgnorePlacement(false)).apply { minZoom = 12f })
            st.addLayer(SymbolLayer(LYR_ROAD_ICONS, SRC_ROAD_ICONS).withProperties(
                iconImage(get("icon")), iconAllowOverlap(true), iconIgnorePlacement(true)))
            // Shelters, gauges, reports, sensors, cyclone, home: icons + labels for my shelter / home.
            // Labels wrap to 2 lines at 12 em; the text is already shortened at a word boundary with "…".
            st.addLayer(SymbolLayer(LYR_POINTS, SRC_POINTS).withProperties(
                iconImage(get("icon")), iconAllowOverlap(true), iconIgnorePlacement(true),
                textField(get("label")), textSize(11.5f), textFont(arrayOf("Noto Sans Regular")), textMaxWidth(12f),
                textOffset(arrayOf(0f, 1.5f)), textAnchor(Property.TEXT_ANCHOR_TOP), textOptional(true), textAllowOverlap(false),
                textColor(if (dark) "#f8fafc" else "#0f172a"), textHaloColor(if (dark) "#000000" else "#ffffff"), textHaloWidth(1.5f)))
            // Normal mode only: the other shelters' names, from zoom 14 (in emergency mode only my shelter is named)
            if (!dark) st.addLayer(SymbolLayer("ss-shelter-labels", SRC_POINTS).withProperties(
                textField(get("label2")), textSize(11f), textFont(arrayOf("Noto Sans Regular")), textMaxWidth(12f),
                textOffset(arrayOf(0f, 1.3f)), textAnchor(Property.TEXT_ANCHOR_TOP), textOptional(true), textAllowOverlap(false),
                textColor("#334155"), textHaloColor("#ffffff"), textHaloWidth(1.5f)).apply { minZoom = 14f })
            // You: blue dot with a white ring, always on top
            st.addLayer(CircleLayer("ss-me", SRC_ME).withProperties(
                circleRadius(8f), circleColor(you), circleStrokeColor(if (dark) "#e2e8f0" else "#ffffff"), circleStrokeWidth(3f)))
        }

        private fun coords(pts: List<DoubleArray>) = JSONArray().apply { pts.forEach { put(JSONArray().put(it[0]).put(it[1])) } }

        fun polygons(items: List<Pair<List<DoubleArray>, JSONObject>>): String = fc(items.filter { it.first.size >= 3 }.map { (ring, props) ->
            val r = if (ring.first().contentEquals(ring.last())) ring else ring + listOf(ring.first())
            feature(JSONObject().put("type", "Polygon").put("coordinates", JSONArray().put(coords(r))), props)
        })

        fun lines(items: List<Pair<List<DoubleArray>, JSONObject>>): String = fc(items.filter { it.first.size >= 2 }.map { (pts, props) ->
            feature(JSONObject().put("type", "LineString").put("coordinates", coords(pts)), props)
        })

        fun points(ps: List<MapPoint>): String = fc(ps.map { p ->
            val icon = when (p.kind) {
                "gauge" -> MapIcons.PREFIX + "gauge_" + (p.level?.takeIf { it in setOf("WARNING", "DANGER", "EXTREME_DANGER") } ?: "NORMAL")
                else -> if (p.kind.startsWith(MapIcons.PREFIX)) p.kind else MapIcons.PREFIX + p.kind
            }
            val mine = p.kind.startsWith("shelter_mine")
            val label = if (mine || p.kind == "home") shortLabel(p.title) else ""
            val label2 = if (p.kind.startsWith("shelter") && !mine) shortLabel(p.title) else ""
            feature(JSONObject().put("type", "Point").put("coordinates", JSONArray().put(p.lon).put(p.lat)),
                JSONObject().put("kind", p.kind).put("icon", icon).put("title", p.title).put("sub", p.subtitle).put("label", label).put("label2", label2)
                    .put("level", p.level ?: "").put("id", p.id))
        })

        private fun feature(geom: JSONObject, props: JSONObject) =
            JSONObject().put("type", "Feature").put("geometry", geom).put("properties", props)

        private fun fc(fs: List<JSONObject>) =
            JSONObject().put("type", "FeatureCollection").put("features", JSONArray(fs)).toString()
    }
}
