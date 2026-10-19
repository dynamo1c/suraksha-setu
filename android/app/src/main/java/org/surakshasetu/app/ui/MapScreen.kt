package org.surakshasetu.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Air
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Grain
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.MyLocation
import androidx.compose.material.icons.outlined.Thermostat
import androidx.compose.material.icons.outlined.WaterDrop
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SmallFloatingActionButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.surakshasetu.app.R
import org.surakshasetu.app.map.AppMap
import org.surakshasetu.app.map.MapContent
import org.surakshasetu.app.map.MapFocus
import org.surakshasetu.app.map.MapIcons
import org.surakshasetu.app.map.MapPoint
import org.surakshasetu.app.map.MapRoad
import org.surakshasetu.app.map.MapTap
import org.surakshasetu.app.map.MapZone
import org.surakshasetu.app.map.WeatherField
import org.surakshasetu.app.ui.theme.LevelPill
import org.surakshasetu.app.ui.theme.MapColors
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.fmt
import org.surakshasetu.app.ui.theme.shelterKindText
import org.surakshasetu.app.data.AreaShelter
import org.surakshasetu.app.data.shelterIcon
import org.surakshasetu.app.data.haversineKm

/** Map tab: my region with shelters, hospitals, river gauges, home, and a weather layer. */
@Composable
fun MapScreen(vm: MainViewModel) {
    val area by vm.area.collectAsStateWithLifecycle()
    val hospitals by vm.hospitals.collectAsStateWithLifecycle()
    val outlook by vm.outlook.collectAsStateWithLifecycle()
    val overview by vm.overview.collectAsStateWithLifecycle()
    val here by vm.here.collectAsStateWithLifecycle()
    var layer by rememberSaveable { mutableStateOf("area") }      // area | wind | rain | humidity | temp
    var tap by remember { mutableStateOf<MapTap?>(null) }
    var recenter by remember { mutableIntStateOf(0) }
    val prefs = vm.repo.prefs
    var legendOpen by remember { mutableStateOf(prefs.legendOpen) }
    val center = here ?: if (prefs.hasHome) prefs.homeLat to prefs.homeLon else null
    LaunchedEffect(center?.let { (it.first * 20).toInt() to (it.second * 20).toInt() }) { vm.loadMap() }

    val v = when (layer) {
        "wind" -> WeatherField.Var.WIND; "rain" -> WeatherField.Var.RAIN
        "humidity" -> WeatherField.Var.HUMIDITY; "temp" -> WeatherField.Var.TEMP; else -> null
    }
    // ~120k pixels of bilinear sampling: off the main thread so switching layers never stutters.
    val image by androidx.compose.runtime.produceState<org.surakshasetu.app.map.MapImage?>(null, overview, v) {
        value = if (v == null) null else overview?.let { o -> kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.Default) { WeatherField.render(o, v) } }
    }

    val content = remember(area, hospitals, outlook, here, image) {
        val pts = ArrayList<MapPoint>()
        // No emergency: the official (fixed) shelters near you, standby = white disc with a green ring, open = filled green.
        // During one: the shelters open for it (kind icons as in emergency mode).
        area.shelters.forEach { pts += MapPoint(shelterIcon(it.kind, it.status), it.lat, it.lon, it.name, shelterSub(it, center), id = "shelter:${it.id}") }
        hospitals.forEach { pts += MapPoint("hospital", it.lat, it.lon, it.name, if (it.status == "clinic") "Clinic" else "Hospital") }
        outlook?.rivers?.forEach {
            pts += MapPoint("gauge", it.lat, it.lon, "${it.river} river gauge", "${it.name} · ${it.ratio?.let { r -> "${fmt(r, 1)}× normal" } ?: ""}",
                level = it.severity)
        }
        outlook?.cyclones?.forEach { pts += MapPoint("cyclone", it.lat, it.lon, it.name, "${fmt(it.windKt)} kt · ${fmt(it.distanceKm)} km away", "SEVERE") }
        area.reports.forEach { pts += MapPoint("report", it.lat, it.lon, it.name.replace('_', ' ').replaceFirstChar(Char::uppercase), "Verified citizen report") }
        if (prefs.hasHome) pts += MapPoint("home", prefs.homeLat, prefs.homeLon, "Home", "Your home pin")
        here?.let { pts += MapPoint("me", it.first, it.second, "You", "Your position (on this phone only)") }
        MapContent(
            points = pts,
            zones = area.hazards.map { MapZone(it.ring, it.severity, it.name.ifBlank { "Danger zone" }, it.kind) },
            roads = area.roads.map { MapRoad(it.points, it.status, it.name ?: "Road ${it.status}", it.closed, it.cause) },
            emergencyZone = area.emergencyZone,
            image = image,
        )
    }
    // Home "Show on map": centre on that shelter once and open its card.
    val shown = vm.mapShelter?.let { id -> area.shelters.firstOrNull { it.id == id } }
    LaunchedEffect(shown) {
        shown?.let { tap = MapTap(it.name, shelterSub(it, center), shelterIcon(it.kind, it.status), null, "shelter:${it.id}"); layer = "area" }
    }
    val focus = when {
        shown != null && v == null -> MapFocus("shelter-${shown.id}-$recenter", listOf(doubleArrayOf(shown.lon, shown.lat)), 15.0)
        v != null -> MapFocus("india-$layer", listOf(doubleArrayOf(68.0, 7.0), doubleArrayOf(97.0, 35.0)), padTopDp = 110)
        center != null -> MapFocus("here-$recenter", listOf(doubleArrayOf(center.second, center.first)), 12.5)
        else -> MapFocus("india", listOf(doubleArrayOf(68.0, 7.0), doubleArrayOf(97.0, 35.0)), padTopDp = 110)
    }

    Box(Modifier.fillMaxSize()) {
        AppMap(content, dark = false, focus = focus, modifier = Modifier.fillMaxSize()) {
            tap = it
            if (legendOpen) { legendOpen = false; prefs.legendOpen = false }      // a tap on the map closes the legend
        }

        Column(Modifier.fillMaxWidth()) {
            LayerChips(layer) { layer = it; tap = null }
            if (v != null) ScaleBar(v, center?.let { c -> overview?.let { WeatherField.valueAt(it, v, c.first, c.second) } })
        }

        if (v == null) Legend(
            open = legendOpen, onToggle = { legendOpen = !legendOpen; prefs.legendOpen = legendOpen },
            shelters = area.shelters, hospitals = hospitals.size, gauges = outlook?.rivers?.size ?: 0,
            zones = area.hazards.size, blocked = area.roads.count { it.status == "blocked" }, flooded = area.roads.count { it.status != "blocked" },
            reports = area.reports.size, home = prefs.hasHome, me = here != null,
            modifier = Modifier.align(Alignment.BottomStart).padding(start = 12.dp, bottom = 12.dp, end = 76.dp),   // clear of recenter
        )
        SmallFloatingActionButton(onClick = { vm.mapShelter = null; recenter++; layer = "area" }, Modifier.align(Alignment.BottomEnd).padding(16.dp),
            containerColor = P.surface, contentColor = P.blue) { Icon(Icons.Outlined.MyLocation, stringResource(R.string.my_area)) }

        tap?.let { t ->
            Row(Modifier.align(Alignment.BottomCenter).padding(start = 12.dp, end = 12.dp, bottom = 76.dp).fillMaxWidth()
                .clip(RoundedCornerShape(16.dp)).background(P.surface).border(1.dp, P.line, RoundedCornerShape(16.dp)).padding(14.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(t.title, style = MaterialTheme.typography.titleMedium, color = P.ink)
                    if (t.subtitle.isNotBlank()) Text(t.subtitle, style = MaterialTheme.typography.bodySmall, color = P.muted)
                }
                t.level?.let { LevelPill(it) }
                IconButton(onClick = { tap = null }) { Icon(Icons.Outlined.Close, "Close", tint = P.muted) }
            }
        }
    }
}

/** Area · Wind · Rain · Humidity · Temp. Scrolls sideways; a fade on the right says there is more. */
@Composable
private fun LayerChips(selected: String, onSelect: (String) -> Unit) {
    val chips: List<Triple<String, Int, ImageVector>> = listOf(
        Triple("area", R.string.layer_area, Icons.Outlined.Home), Triple("wind", R.string.layer_wind, Icons.Outlined.Air),
        Triple("rain", R.string.layer_rain, Icons.Outlined.Grain), Triple("humidity", R.string.layer_humidity, Icons.Outlined.WaterDrop),
        Triple("temp", R.string.layer_temp, Icons.Outlined.Thermostat),
    )
    Box(Modifier.fillMaxWidth()) {
        LazyRow(contentPadding = PaddingValues(start = 12.dp, end = 28.dp, top = 10.dp, bottom = 6.dp), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            items(chips) { (k, label, icon) ->
                val on = selected == k
                FilterChip(
                    on, { onSelect(k) }, { Text(stringResource(label), style = MaterialTheme.typography.labelMedium.copy(letterSpacing = 0.sp)) },
                    leadingIcon = { Icon(icon, null, modifier = Modifier.size(14.dp)) },
                    colors = FilterChipDefaults.filterChipColors(containerColor = P.surface, selectedContainerColor = P.blue,
                        selectedLabelColor = Color.White, selectedLeadingIconColor = Color.White, iconColor = P.muted, labelColor = P.ink),
                    border = FilterChipDefaults.filterChipBorder(true, on, borderColor = P.line, selectedBorderColor = P.blue),
                )
            }
        }
        // Fade on the right edge
        Box(Modifier.align(Alignment.CenterEnd).width(28.dp).height(52.dp)
            .background(Brush.horizontalGradient(listOf(Color.Transparent, P.bg.copy(alpha = 0.9f)))))
    }
}

/** The weather layer's colour scale as a slim bar under the chips (min, max, unit, value here). */
@Composable
private fun ScaleBar(v: WeatherField.Var, here: Double?) {
    Column(Modifier.padding(horizontal = 16.dp).fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(P.surface.copy(alpha = 0.94f))
        .border(1.dp, P.line, RoundedCornerShape(10.dp)).padding(horizontal = 10.dp, vertical = 6.dp)) {
        val lo = v.stops.first().first; val hi = v.stops.last().first
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("${fmt(lo)}", style = MaterialTheme.typography.labelSmall, color = P.muted)
            Box(Modifier.weight(1f).padding(horizontal = 8.dp).height(8.dp).clip(RoundedCornerShape(4.dp)).background(
                Brush.horizontalGradient((0..20).map { Color(WeatherField.colorFor(v, lo + (hi - lo) * it / 20.0) or (0xFF shl 24)) })))
            Text("${fmt(hi)} ${v.unit}", style = MaterialTheme.typography.labelSmall, color = P.muted)
        }
        Text(stringResource(R.string.scale_source) + (here?.let { " · " + stringResource(R.string.scale_here, "${fmt(it)} ${v.unit}") } ?: ""),
            style = MaterialTheme.typography.labelSmall, color = P.faint)
    }
}

/**
 * Collapsible legend. Collapsed (default): a small "Legend" pill with the layer icons in a row. Open: one row
 * per layer with the same icon as on the map and its count. Rows with nothing on the map are hidden.
 * The choice is remembered (prefs.legendOpen); tapping the map closes it.
 */
@Composable
private fun Legend(
    open: Boolean, onToggle: () -> Unit,
    shelters: List<AreaShelter>, hospitals: Int, gauges: Int, zones: Int, blocked: Int, flooded: Int, reports: Int, home: Boolean, me: Boolean,
    modifier: Modifier,
) {
    val rows = buildList {
        // shelters by kind: official standby / open, opened buildings, relief camps (rows with 0 hidden)
        val standby = shelters.count { it.kind == "official" && it.status == "standby" }
        val open = shelters.count { it.kind == "official" && it.status == "open" }
        val buildings = shelters.count { it.kind == "building" }
        val camps = shelters.count { it.kind == "camp" }
        if (standby > 0) add(Triple("shelter_standby", R.string.legend_official_shelter, standby))
        if (open > 0) add(Triple("shelter", if (standby > 0) R.string.legend_shelter_open else R.string.legend_official_shelter, open))
        if (buildings > 0) add(Triple("shelter_building", R.string.legend_opened_building, buildings))
        if (camps > 0) add(Triple("shelter_camp", R.string.legend_relief_camp, camps))
        if (hospitals > 0) add(Triple("hospital", R.string.legend_hospital, hospitals))
        if (gauges > 0) add(Triple("gauge_NORMAL", R.string.legend_gauge, gauges))
        if (zones > 0) add(Triple("zone", R.string.legend_danger_zone, zones))
        if (blocked > 0) add(Triple("road_blocked", R.string.legend_blocked_road, blocked))
        if (flooded > 0) add(Triple("road_flooded", R.string.legend_flooded_road, flooded))
        if (reports > 0) add(Triple("report", R.string.legend_report, reports))
        if (home) add(Triple("home", R.string.legend_home, -1))
        if (me) add(Triple("me", R.string.legend_you, -1))
    }
    val shape = RoundedCornerShape(if (open) 12.dp else 50.dp)
    Column(modifier.clip(shape).background(P.surface).border(1.dp, P.line, shape).clickable(onClick = onToggle)
        .padding(horizontal = 10.dp, vertical = if (open) 8.dp else 6.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
        if (!open) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(stringResource(R.string.legend), style = MaterialTheme.typography.labelLarge, color = P.ink2,
                    modifier = Modifier.padding(end = 4.dp))
                rows.forEach { (icon, _, _) -> LegendIcon(icon, 16.dp) }
            }
        } else {
            rows.forEach { (icon, label, count) ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    LegendIcon(icon, 18.dp)
                    Spacer(Modifier.width(8.dp))
                    Text(stringResource(label) + (if (count >= 0) " ($count)" else ""), style = MaterialTheme.typography.bodySmall, color = P.ink2)
                }
            }
        }
    }
}

/** The same mark as on the map: icon disc, danger-zone swatch or the blue "you" dot. */
@Composable
private fun LegendIcon(icon: String, size: androidx.compose.ui.unit.Dp) {
    when (icon) {
        "zone" -> Box(Modifier.size(size, size * 0.66f).clip(RoundedCornerShape(3.dp)).background(Color(MapColors.DANGER).copy(alpha = 0.35f))
            .border(1.5.dp, Color(MapColors.DANGER), RoundedCornerShape(3.dp)))
        "me" -> Box(Modifier.size(size).clip(CircleShape).background(Color.White).padding(2.dp).clip(CircleShape).background(Color(MapColors.YOU)))
        else -> Box(Modifier.size(size).clip(CircleShape).background(Color(MapIcons.fill(icon, false)))
            .then(when (icon) {
                "hospital" -> Modifier.border(1.dp, P.faint, CircleShape)
                "shelter_standby" -> Modifier.border(2.dp, Color(MapColors.SAFE), CircleShape)
                else -> Modifier
            }), contentAlignment = Alignment.Center) {
            Icon(painterResource(MapIcons.glyph(icon)), null, tint = Color(MapIcons.glyphColor(icon)), modifier = Modifier.size(size * 0.66f))
        }
    }
}

/** Tap card line for a shelter: kind, standby/open, places, distance. */
private fun shelterSub(s: AreaShelter, from: Pair<Double, Double>?): String = listOfNotNull(
    shelterKindText(s.kind),
    if (s.status == "standby") "opens in an emergency" else "${s.free} of ${s.capacity} places free",
    // measured on the phone from the same point as Home (the server's "km" is from the rounded query point)
    "${fmt(from?.let { haversineKm(it.first, it.second, s.lat, s.lon) } ?: s.km, 1)} km",
).joinToString(" · ")
