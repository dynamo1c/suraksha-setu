package org.surakshasetu.app.ui

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.TrendingDown
import androidx.compose.material.icons.automirrored.outlined.TrendingFlat
import androidx.compose.material.icons.automirrored.outlined.TrendingUp
import androidx.compose.material.icons.outlined.Air
import androidx.compose.material.icons.outlined.Campaign
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Cyclone
import androidx.compose.material.icons.outlined.Compress
import androidx.compose.material.icons.outlined.Grain
import androidx.compose.material.icons.outlined.LocationOff
import androidx.compose.material.icons.outlined.RadioButtonUnchecked
import androidx.compose.material.icons.outlined.Thermostat
import androidx.compose.material.icons.outlined.Tsunami
import androidx.compose.material.icons.outlined.WaterDrop
import androidx.compose.material.icons.outlined.Waves
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.res.stringResource
import kotlinx.coroutines.delay
import org.surakshasetu.app.R
import org.surakshasetu.app.ui.theme.PrimaryButton
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.surakshasetu.app.data.Outlook
import org.surakshasetu.app.data.River
import org.surakshasetu.app.ui.theme.AppCard
import org.surakshasetu.app.ui.theme.EmptyState
import org.surakshasetu.app.ui.theme.Eyebrow
import org.surakshasetu.app.ui.theme.IconBadge
import org.surakshasetu.app.ui.theme.LevelPill
import org.surakshasetu.app.ui.theme.ListRow
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.Pill
import org.surakshasetu.app.ui.theme.SectionHeader
import org.surakshasetu.app.ui.theme.StatTile
import org.surakshasetu.app.ui.theme.compass
import org.surakshasetu.app.ui.theme.fmt
import org.surakshasetu.app.ui.theme.levelColor
import org.surakshasetu.app.ui.theme.levelSoft
import org.surakshasetu.app.ui.theme.timeAgo
import java.time.LocalDate
import java.time.format.TextStyle
import java.util.Locale
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.outlined.Map
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.style.TextOverflow
import org.surakshasetu.app.data.Area
import org.surakshasetu.app.data.nearestOfficial
import org.surakshasetu.app.ui.theme.SecondaryButton
import org.surakshasetu.app.ui.theme.km

/** Home: "my area today". Area risk, weather now + 3 days, rivers near you, cyclone watch, alerts, readiness. */
@Composable
fun HomeScreen(vm: MainViewModel, inArea: Boolean = false, onOpenPrepare: () -> Unit, onOpenFamily: () -> Unit, onOpenEmergency: () -> Unit = {},
               onShowShelter: (Long) -> Unit = {}) {
    val state by vm.state.collectAsStateWithLifecycle()
    // "updated 5 min ago" keeps ticking without a new sync
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { delay(30_000); now = System.currentTimeMillis() } }
    val outlook by vm.outlook.collectAsStateWithLifecycle()
    val link by vm.link.collectAsStateWithLifecycle()
    val family by vm.family.collectAsStateWithLifecycle()
    val area by vm.area.collectAsStateWithLifecycle()
    val here by vm.here.collectAsStateWithLifecycle()
    val o = outlook
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Column {
            Text("Hello, ${vm.repo.prefs.name.substringBefore(' ').ifBlank { "there" }}", style = MaterialTheme.typography.headlineMedium, color = P.ink)
            Text(
                (if (o?.mode == "replay") "Replay of ${scenarioName(o.scenario)} · " else "") +
                    (if (link.lastSyncAt > 0) stringResource(R.string.updated_ago, ago(link.lastSyncAt, now)) else stringResource(R.string.connecting)) +
                    if (link.online == false) " · offline" else "",
                style = MaterialTheme.typography.bodyMedium, color = P.muted,
            )
        }
        if (state.atShelter == null) state.evac?.let { e -> EvacBanner(e, { vm.repo.serverNowMs() }, onOpenEmergency) }
        if (state.tracking) BroadcastBanner(state.broadcasts, vm.broadcastDismissed, { vm.broadcastSeen(it) }, { vm.dismissBroadcast(it) })
        if (o == null) {
            AppCard {
                if (vm.repo.place() == null) EmptyState(Icons.Outlined.LocationOff, "Where are you?",
                    "Allow location (or set your home in Settings) to see the weather, rivers and risk for your area.")
                else Row(verticalAlignment = Alignment.CenterVertically) {
                    CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp)
                    Spacer(Modifier.width(12.dp)); Text("Loading your area...", color = P.muted)
                }
            }
        } else {
            if (inArea) OfficialRiskCard(o, onOpenEmergency) else RiskCard(o)
            // During an emergency here the official card + emergency mode carry the shelter; otherwise: where you would go.
            if (!inArea) NearestShelterCard(vm, area, here, onShowShelter)
            WeatherCard(o)
            RiversCard(o.rivers)
            CycloneCard(o)
            val other = o.alerts.filter { it.level != "EMERGENCY" }
            if (other.isNotEmpty()) {
                SectionHeader("Alerts")
                AppCard {
                    other.forEach { a ->
                        ListRow(Icons.Outlined.Campaign, levelColor(a.level), a.title, a.text) { LevelPill(a.level) }
                    }
                }
            }
        }
        ReadinessCard(vm, family?.members?.size ?: 1, onOpenPrepare, onOpenFamily)
        Spacer(Modifier.height(16.dp))
    }
}

fun scenarioName(id: String) = when (id) {
    "michaung_2023" -> "Cyclone Michaung (Dec 2023)"
    "fengal_2024" -> "Cyclone Fengal (2024)"
    "kerala_2024" -> "Wayanad landslides (2024)"
    "assam_2024" -> "Assam floods (2024)"
    "dana_2024" -> "Cyclone Dana (2024)"
    else -> id
}

/** "Your nearest official shelter": from the home pin (else where the phone is), within ~10 km. */
@Composable
private fun NearestShelterCard(vm: MainViewModel, area: Area, here: Pair<Double, Double>?, onShow: (Long) -> Unit) {
    val prefs = vm.repo.prefs
    val fromHome = prefs.hasHome
    val origin = if (fromHome) prefs.homeLat to prefs.homeLon else here ?: return
    val best = remember(area, origin) { nearestOfficial(area.shelters, origin.first, origin.second) }
    AppCard {
        Eyebrow(stringResource(R.string.nearest_title), color = P.green)
        if (best == null) {
            Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(painterResource(R.drawable.map_house), null, tint = P.faint, modifier = Modifier.size(22.dp))
                Spacer(Modifier.width(10.dp))
                Column {
                    Text(stringResource(R.string.nearest_none), style = MaterialTheme.typography.titleSmall, color = P.ink)
                    Text(stringResource(R.string.nearest_none_sub), style = MaterialTheme.typography.bodySmall, color = P.muted)
                }
            }
            return@AppCard
        }
        val (s, d) = best
        Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(40.dp).clip(CircleShape).background(if (s.status == "open") P.green else P.surface)
                .border(2.dp, P.green, CircleShape), contentAlignment = Alignment.Center) {
                Icon(painterResource(R.drawable.map_house), null, tint = if (s.status == "open") Color.White else P.green,
                    modifier = Modifier.size(22.dp))
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(s.name, style = MaterialTheme.typography.titleMedium, color = P.ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
                Text(stringResource(if (fromHome) R.string.nearest_from_home else R.string.nearest_from_here, km(d * 1000)),
                    style = MaterialTheme.typography.bodySmall, color = P.muted)
            }
        }
        Row(Modifier.padding(top = 8.dp).horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            if (s.capacity > 0) Pill(stringResource(R.string.nearest_places, s.capacity), P.ink2, P.surface2)
            if (s.status == "open") Pill(stringResource(R.string.nearest_open), P.green, P.greenSoft)
            else Pill(stringResource(R.string.nearest_standby), P.muted, P.surface2)
        }
        SecondaryButton(stringResource(R.string.show_on_map), { onShow(s.id) }, Modifier.padding(top = 10.dp).fillMaxWidth(),
            icon = Icons.Outlined.Map)
    }
}

@Composable
private fun OfficialRiskCard(o: Outlook, onOpen: () -> Unit) {
    // An official declaration always outranks the model: the model's own reading becomes a small line.
    AppCard(tint = P.redSoft) {
        Eyebrow(stringResource(R.string.risk_title), color = P.red)
        Text(stringResource(R.string.risk_official_title), fontSize = 26.sp, fontWeight = FontWeight.Bold, color = P.red)
        Spacer(Modifier.height(4.dp))
        Text(stringResource(R.string.risk_official_body), style = MaterialTheme.typography.bodyMedium, color = P.ink2)
        Spacer(Modifier.height(10.dp))
        PrimaryButton(stringResource(R.string.risk_open_emergency), onOpen, Modifier.fillMaxWidth(), color = P.red)
        o.risk?.let { r ->
            Text(stringResource(R.string.risk_model_line, r.level.lowercase().replaceFirstChar(Char::uppercase), (r.score * 100).toInt()),
                style = MaterialTheme.typography.bodySmall, color = P.muted, modifier = Modifier.padding(top = 8.dp))
        }
    }
}

@Composable
private fun ago(ms: Long, now: Long): String {
    val m = ((now - ms) / 60_000).toInt()
    return when {
        m < 1 -> stringResource(R.string.time_just_now)
        m < 60 -> stringResource(R.string.time_min_ago, m)
        else -> stringResource(R.string.time_h_ago, m / 60)
    }
}

@Composable
private fun RiskCard(o: Outlook) {
    val r = o.risk ?: return
    val c = levelColor(r.level)
    AppCard(tint = levelSoft(r.level)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Eyebrow(stringResource(R.string.risk_title), color = c)
                Text(r.level.lowercase().replaceFirstChar(Char::uppercase), fontSize = 30.sp, fontWeight = FontWeight.Bold, color = c)
            }
            Box(contentAlignment = Alignment.Center) {
                CircularProgressIndicator(progress = { r.score.toFloat().coerceIn(0.02f, 1f) }, modifier = Modifier.size(56.dp),
                    color = c, trackColor = c.copy(alpha = 0.15f), strokeWidth = 6.dp, strokeCap = StrokeCap.Round)
                Text("${(r.score * 100).toInt()}", fontWeight = FontWeight.Bold, color = c)
            }
        }
        Spacer(Modifier.height(6.dp))
        Text(r.reason, style = MaterialTheme.typography.bodyMedium, color = P.ink2)
        Text("Same explainable model as the command center: rain, rain intensity, gusts, rivers.", style = MaterialTheme.typography.bodySmall, color = P.muted)
    }
}

@Composable
private fun WeatherCard(o: Outlook) {
    val w = o.weather ?: return
    AppCard {
        Eyebrow("Weather now")
        Row(verticalAlignment = Alignment.Bottom) {
            if (w.tempC != null) {
                Text("${fmt(w.tempC)}°", fontSize = 56.sp, fontWeight = FontWeight.Light, color = P.ink)
                Spacer(Modifier.width(12.dp))
                Column(Modifier.padding(bottom = 12.dp)) {
                    w.feelsC?.let { Text("Feels like ${fmt(it)}°", color = P.ink2, style = MaterialTheme.typography.titleSmall) }
                    Text(condition(w.rain24, w.windKt), color = P.muted, style = MaterialTheme.typography.bodySmall)
                }
            } else {
                Text(condition(w.rain24, w.windKt), style = MaterialTheme.typography.titleLarge, color = P.ink, modifier = Modifier.padding(vertical = 6.dp))
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            StatTile(fmt(w.humidity), "%", "Humidity", Modifier.weight(1f), Icons.Outlined.WaterDrop)
            StatTile(fmt(w.windKt), "kt ${compass(w.windDir)}", "Wind", Modifier.weight(1f), Icons.Outlined.Air)
        }
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            StatTile(fmt(w.rain24), "mm", "Rain 24 h", Modifier.weight(1f), Icons.Outlined.Grain)
            StatTile(fmt(w.gustKt), "kt", "Gusts", Modifier.weight(1f), Icons.Outlined.Air)
            StatTile(fmt(w.pressure), "hPa", "Pressure", Modifier.weight(1.15f), Icons.Outlined.Compress)
        }
        if (w.windKt != null) Text("Wind ${fmt(w.windKt)} kt = ${fmt(w.windKt * 1.852)} km/h · gusts ${fmt((w.gustKt ?: 0.0) * 1.852)} km/h",
            style = MaterialTheme.typography.bodySmall, color = P.muted, modifier = Modifier.padding(top = 6.dp))
        if (w.days.isNotEmpty()) {
            Spacer(Modifier.height(12.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                w.days.forEachIndexed { i, d ->
                    Column(Modifier.weight(1f).clip(RoundedCornerShape(12.dp)).background(P.surface2).padding(10.dp)) {
                        Text(if (i == 0) "Today" else dayName(d.date), style = MaterialTheme.typography.labelMedium, color = P.muted)
                        Text("${fmt(d.tMax)}° / ${fmt(d.tMin)}°", style = MaterialTheme.typography.titleSmall, color = P.ink)
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Outlined.Grain, null, tint = P.blue, modifier = Modifier.size(13.dp))
                            Text(" ${fmt(d.rainMm)} mm", style = MaterialTheme.typography.bodySmall, color = P.blue)
                        }
                        d.rainProb?.let { Text("${fmt(it)} % chance", style = MaterialTheme.typography.bodySmall, color = P.muted) }
                    }
                }
            }
        }
        Text(w.source, style = MaterialTheme.typography.labelSmall, color = P.faint, modifier = Modifier.padding(top = 8.dp))
    }
}

private fun dayName(date: String) = runCatching {
    LocalDate.parse(date).dayOfWeek.getDisplayName(TextStyle.SHORT, Locale.getDefault())
}.getOrDefault(date)

/** Plain words for the weather (IMD rain bands, Beaufort-ish wind). */
fun condition(rain24: Double?, windKt: Double?): String {
    val r = rain24 ?: 0.0; val w = windKt ?: 0.0
    val rain = when {
        r >= 204.5 -> "Extremely heavy rain"; r >= 115.6 -> "Very heavy rain"; r >= 64.5 -> "Heavy rain"
        r >= 15.6 -> "Moderate rain"; r >= 2.5 -> "Light rain"; r > 0.2 -> "Drizzle"; else -> "Dry"
    }
    val wind = when { w >= 48 -> ", storm-force wind"; w >= 34 -> ", gale-force wind"; w >= 22 -> ", strong wind"; w >= 11 -> ", breezy"; else -> "" }
    return rain + wind
}

@Composable
private fun RiversCard(rivers: List<River>) {
    if (rivers.isEmpty()) return
    SectionHeader("Rivers near you")
    AppCard {
        rivers.forEach { r ->
            ListRow(Icons.Outlined.Waves, levelColor(r.severity), if (r.river.isBlank() || r.name.startsWith(r.river)) r.name else "${r.river} · ${r.name}",
                "${fmt(r.distanceKm)} km away · ${r.ratio?.let { "${fmt(it, 1)}× normal flow" } ?: "no reading"}" +
                    (r.forecastSeverity?.takeIf { it != r.severity }?.let { " · forecast ${it.lowercase().replace('_', ' ')}" } ?: "")) {
                Column(horizontalAlignment = Alignment.End) {
                    LevelPill(r.severity)
                    Spacer(Modifier.height(4.dp))
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        val (ic, col) = when (r.trend) {
                            "RISING" -> Icons.AutoMirrored.Outlined.TrendingUp to P.amber
                            "FALLING" -> Icons.AutoMirrored.Outlined.TrendingDown to P.green
                            else -> Icons.AutoMirrored.Outlined.TrendingFlat to P.muted
                        }
                        if (r.forecast.size >= 2) Sparkline(r.forecast, col)
                        if (r.trend != null) Icon(ic, r.trend, tint = col, modifier = Modifier.size(18.dp))
                    }
                }
            }
        }
        Text("GloFAS river forecasts via Open-Meteo; levels compared with this river's normal flow.",
            style = MaterialTheme.typography.labelSmall, color = P.faint)
    }
}

@Composable
private fun Sparkline(values: List<Double>, color: Color) {
    Canvas(Modifier.width(54.dp).height(18.dp).padding(end = 4.dp)) {
        val mx = values.max().coerceAtLeast(1e-6); val mn = values.min()
        val path = Path()
        values.forEachIndexed { i, v ->
            val x = size.width * i / (values.size - 1)
            val y = size.height - (if (mx > mn) ((v - mn) / (mx - mn)).toFloat() else 0.5f) * size.height
            if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        drawPath(path, color, style = Stroke(width = 2.dp.toPx(), cap = StrokeCap.Round))
        drawCircle(color, 2.5.dp.toPx(), Offset(0f, size.height - (if (mx > mn) ((values[0] - mn) / (mx - mn)).toFloat() else 0.5f) * size.height))
    }
}

@Composable
private fun CycloneCard(o: Outlook) {
    SectionHeader("Cyclone watch")
    AppCard {
        if (o.cyclones.isEmpty()) {
            ListRow(Icons.Outlined.Cyclone, P.green, "No cyclone near India right now",
                "Watched from the command center's storm feed. You will be alerted if one forms.")
        }
        o.cyclones.forEach { c ->
            val lvl = when { c.distanceKm < 200 -> "SEVERE"; c.distanceKm < 500 -> "HIGH"; else -> "MODERATE" }
            ListRow(Icons.Outlined.Cyclone, levelColor(lvl), c.name.lowercase().split(' ').joinToString(" ") { it.replaceFirstChar(Char::uppercase) },
                "${gradeName(c.grade)} · ${fmt(c.windKt)} kt (${fmt((c.windKt ?: 0.0) * 1.852)} km/h)") {
                LevelPill(lvl, "${fmt(c.distanceKm)} km")
            }
        }
    }
}

private fun gradeName(g: String) = when (g.uppercase()) {
    "D" -> "Depression"; "DD" -> "Deep depression"; "CS" -> "Cyclonic storm"; "SCS" -> "Severe cyclonic storm"
    "VSCS" -> "Very severe cyclonic storm"; "ESCS" -> "Extremely severe cyclonic storm"; "SUCS" -> "Super cyclone"
    else -> g.ifBlank { "Storm" }
}

// ---------- readiness ----------

data class ReadyItem(val label: String, val ok: Boolean, val tab: String)

fun readiness(ctx: Context, vm: MainViewModel, members: Int): List<ReadyItem> {
    fun has(p: String) = ContextCompat.checkSelfPermission(ctx, p) == PackageManager.PERMISSION_GRANTED
    val prefs = vm.repo.prefs
    return listOf(
        ReadyItem("Family added", members > 1, "family"),
        ReadyItem("Go-bag ready", prefs.goBag.size >= GO_BAG.size * 0.7, "prepare"),
        ReadyItem("Family plan written", prefs.meetingPoint.isNotBlank(), "prepare"),
        ReadyItem("Offline shelters saved", vm.repo.hasOfflinePack(), "settings"),
        ReadyItem("Location allowed", has(Manifest.permission.ACCESS_FINE_LOCATION), "settings"),
        ReadyItem("SMS fallback ready", has(Manifest.permission.SEND_SMS) && prefs.gatewayNumber.isNotBlank(), "settings"),
        ReadyItem("Alerts allowed", Build.VERSION.SDK_INT < 33 || has(Manifest.permission.POST_NOTIFICATIONS), "settings"),
    )
}

@Composable
private fun ReadinessCard(vm: MainViewModel, members: Int, onPrepare: () -> Unit, onFamily: () -> Unit) {
    val items = readiness(LocalContext.current, vm, members)
    val pct = 100 * items.count { it.ok } / items.size
    SectionHeader("Are you ready?")
    AppCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(contentAlignment = Alignment.Center) {
                CircularProgressIndicator(progress = { pct / 100f }, Modifier.size(58.dp), color = if (pct >= 70) P.green else P.amber,
                    trackColor = P.line, strokeWidth = 6.dp, strokeCap = StrokeCap.Round)
                Text("$pct%", fontWeight = FontWeight.Bold, color = P.ink, fontSize = 14.sp)
            }
            Spacer(Modifier.width(14.dp))
            Column {
                Text(if (pct >= 70) "You are well prepared" else "A few steps left", style = MaterialTheme.typography.titleMedium, color = P.ink)
                Text("Being ready before the cyclone is what keeps people safe.", style = MaterialTheme.typography.bodySmall, color = P.muted)
            }
        }
        Spacer(Modifier.height(8.dp))
        items.forEach { it ->
            Row(Modifier.fillMaxWidth().padding(vertical = 3.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(if (it.ok) Icons.Outlined.CheckCircle else Icons.Outlined.RadioButtonUnchecked, null,
                    tint = if (it.ok) P.green else P.faint, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(10.dp))
                Text(it.label, Modifier.weight(1f), color = if (it.ok) P.muted else P.ink, style = MaterialTheme.typography.bodyMedium)
                if (!it.ok && it.tab != "settings") Pill("To do", P.blue, P.blueSoft)
            }
        }
        Row(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Text("Open Prepare", color = P.blue, style = MaterialTheme.typography.labelLarge,
                modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable(onClick = onPrepare).padding(6.dp))
            Text("Open Family", color = P.blue, style = MaterialTheme.typography.labelLarge,
                modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable(onClick = onFamily).padding(6.dp))
        }
    }
}
