package org.surakshasetu.app.ui

import android.Manifest
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.offset
import androidx.compose.material.icons.outlined.Route
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.Velocity
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlin.math.roundToInt
import org.surakshasetu.app.R
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Bolt
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Flood
import androidx.compose.material.icons.outlined.Forest
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material.icons.outlined.HelpOutline
import androidx.compose.material.icons.outlined.House
import androidx.compose.material.icons.outlined.Landslide
import androidx.compose.material.icons.outlined.LocalFireDepartment
import androidx.compose.material.icons.outlined.MedicalServices
import androidx.compose.material.icons.outlined.MyLocation
import androidx.compose.material.icons.outlined.NearMe
import androidx.compose.material.icons.outlined.ReportProblem
import androidx.compose.material.icons.outlined.Sms
import androidx.compose.material.icons.outlined.Warning
import androidx.compose.material.icons.outlined.Water
import androidx.compose.material.icons.outlined.Wifi
import androidx.compose.material.icons.outlined.WifiOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SmallFloatingActionButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.surakshasetu.app.data.Repo
import org.surakshasetu.app.data.shelterIcon
import androidx.compose.ui.res.painterResource
import org.surakshasetu.app.map.AppMap
import org.surakshasetu.app.map.MapContent
import org.surakshasetu.app.map.MapFocus
import org.surakshasetu.app.map.MapPoint
import org.surakshasetu.app.map.MapRoad
import org.surakshasetu.app.map.MapTap
import org.surakshasetu.app.map.MapZone
import org.surakshasetu.app.tracking.TrackingService
import org.surakshasetu.app.ui.theme.CallStrip
import org.surakshasetu.app.ui.theme.Eyebrow
import org.surakshasetu.app.ui.theme.HoldButton
import org.surakshasetu.app.ui.theme.LevelPill
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.Pill
import org.surakshasetu.app.ui.theme.call
import org.surakshasetu.app.ui.theme.fmt
import org.surakshasetu.app.ui.theme.km
import org.surakshasetu.app.ui.theme.levelColor
import org.surakshasetu.app.ui.theme.levelSoft
import org.surakshasetu.app.ui.theme.timeAgo
import org.surakshasetu.app.ui.theme.shelterKindRes
import org.surakshasetu.app.ui.theme.shelterKindText
import org.surakshasetu.app.wire.Wire

/** The three stops of the bottom sheet (fraction of the screen the sheet covers). */
private enum class Stop(val cover: Float) { PEEK(0.34f), HALF(0.48f), FULL(1f) }

/**
 * Emergency mode, map first: the map fills the screen, a compact status strip is pinned on top, and a
 * bottom sheet with three stops (peek 34 % = the two big actions + a one-line shelter summary; half
 * 48 % = + the shelter card, the default; full = everything) sits over it. The camera always frames
 * route + me + shelter with padding equal to the sheet, so nothing hides under it. No animations
 * except the sheet itself (battery).
 */
@Composable
fun EmergencyScreen(vm: MainViewModel, onNormal: () -> Unit) {
    val state by vm.state.collectAsStateWithLifecycle()
    val link by vm.link.collectAsStateWithLifecycle()
    val area by vm.area.collectAsStateWithLifecycle()
    val smsRoute by vm.smsRoute.collectAsStateWithLifecycle()
    val shelters by vm.shelters.collectAsStateWithLifecycle()
    val here by vm.here.collectAsStateWithLifecycle()
    val offline by vm.offline.collectAsStateWithLifecycle()
    val rescue by vm.rescue.collectAsStateWithLifecycle()
    var showThread by rememberSaveable { mutableStateOf(false) }
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var dialog by rememberSaveable { mutableStateOf<String?>(null) }      // help | report
    var tap by remember { mutableStateOf<MapTap?>(null) }
    var reachedDismissed by rememberSaveable { mutableLongStateOf(0L) }
    var camera by remember { mutableStateOf("route") }                    // route | me
    var cameraTick by remember { mutableIntStateOf(0) }
    val snackbar = remember { SnackbarHostState() }
    EventSnackbars(vm, snackbar)

    val hasLocation = ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
    val askLocation = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { TrackingService.start(ctx) }
    LaunchedEffect(state.tracking) { if (state.tracking) TrackingService.start(ctx) }

    // Route: an SMS update ("S2R") wins until a newer one arrives by data (Repo clears it then).
    val sr = smsRoute
    val routePts = remember(sr?.polyline, state.route?.polyline) {
        if (sr != null) runCatching { Wire.decodePolyline(sr.polyline) }.getOrDefault(emptyList()) else state.route?.points ?: emptyList()
    }
    val routeM = sr?.distanceM ?: state.route?.distanceM ?: 0
    val walkMin = if (sr == null) (state.route?.timeS ?: 0) / 60 else 0
    var shelterId = state.shelter?.id
    var shelterName = state.shelter?.name
    var shelterPt = state.shelter?.let { doubleArrayOf(it.lon, it.lat) }
    var shelterKind = state.shelter?.kind ?: "official"
    if (sr != null && sr.shelterId != state.shelter?.id) {
        val p = shelters.firstOrNull { it.id == sr.shelterId } ?: area.shelters.firstOrNull { it.id == sr.shelterId }?.let {
            org.surakshasetu.app.data.PackShelter(it.id, it.name, it.lat, it.lon, it.phone, it.kind)
        }
        shelterId = sr.shelterId
        shelterName = p?.name ?: vm.repo.prefs.smsShelterName ?: "Shelter #${sr.shelterId}"
        shelterPt = p?.let { doubleArrayOf(it.lon, it.lat) } ?: routePts.lastOrNull()
        shelterKind = p?.kind ?: "official"
    }
    val free = area.shelters.firstOrNull { it.id == shelterId }?.free
    val me = here ?: vm.repo.lastFix()?.let { it.lat to it.lon }
    val near = me != null && shelterPt != null && Repo.distanceM(me.first, me.second, shelterPt[1], shelterPt[0]) <= TrackingService.REACHED_M
    val reached = shelterId != null && vm.repo.prefs.reachedShelter == shelterId
    val notice = if (sr != null) "ROUTE CHANGED (${sr.reason}, by SMS ${timeAgo(sr.receivedAt)}). New route to $shelterName: ${km(sr.distanceM.toDouble())}."
    else state.notice?.text

    BoxWithConstraints(Modifier.fillMaxSize().background(P.bg)) {
        val density = LocalDensity.current
        val fullH = maxHeight
        val stripH = 56.dp
        val hPx = with(density) { fullH.toPx() }
        val stripPx = with(density) { stripH.toPx() }
        fun topOf(s: Stop) = if (s == Stop.FULL) stripPx else hPx * (1 - s.cover)
        var stop by rememberSaveable { mutableStateOf(Stop.HALF) }
        val sheetTop = remember { Animatable(hPx * (1 - Stop.HALF.cover)) }
        val content = rememberScrollState()
        fun go(s: Stop) { stop = s; scope.launch { sheetTop.animateTo(topOf(s), tween(220)) } }
        fun nearest(v: Float): Stop {
            val pos = sheetTop.value
            val ordered = listOf(Stop.FULL, Stop.HALF, Stop.PEEK)                 // top to bottom
            if (v < -900f) return ordered.lastOrNull { topOf(it) < pos - 1 } ?: Stop.FULL
            if (v > 900f) return ordered.firstOrNull { topOf(it) > pos + 1 } ?: Stop.PEEK
            return ordered.minBy { kotlin.math.abs(topOf(it) - pos) }
        }

        // A reroute (new route or notice): the sheet goes to half, the old route stays faded for 10 s.
        var oldRoute by remember { mutableStateOf<List<DoubleArray>>(emptyList()) }
        var lastRoute by remember { mutableStateOf(routePts) }
        LaunchedEffect(routePts, notice) {
            if (lastRoute.isNotEmpty() && routePts.isNotEmpty() && lastRoute !== routePts && notice != null) {
                oldRoute = lastRoute
                go(Stop.HALF)
                scope.launch { content.scrollTo(0) }
                lastRoute = routePts
                delay(10_000)
                oldRoute = emptyList()
            } else lastRoute = routePts
        }

        val sheetConnection = remember {
            object : NestedScrollConnection {
                override fun onPreScroll(available: Offset, source: NestedScrollSource): Offset {
                    // Finger moving up: grow the sheet first, then let the content scroll.
                    if (available.y < 0 && sheetTop.value > stripPx + 0.5f) {
                        val to = (sheetTop.value + available.y).coerceAtLeast(stripPx)
                        val used = to - sheetTop.value
                        scope.launch { sheetTop.snapTo(to) }
                        return Offset(0f, used)
                    }
                    return Offset.Zero
                }

                override fun onPostScroll(consumed: Offset, available: Offset, source: NestedScrollSource): Offset {
                    // Finger moving down and the content is at its top: shrink the sheet.
                    if (available.y > 0) {
                        val to = (sheetTop.value + available.y).coerceAtMost(topOf(Stop.PEEK))
                        val used = to - sheetTop.value
                        scope.launch { sheetTop.snapTo(to) }
                        return Offset(0f, used)
                    }
                    return Offset.Zero
                }

                override suspend fun onPreFling(available: Velocity): Velocity {
                    val atFull = sheetTop.value <= stripPx + 0.5f
                    if (atFull && !(available.y > 0 && content.value == 0)) return Velocity.Zero
                    val s = nearest(available.y)
                    stop = s
                    sheetTop.animateTo(topOf(s), tween(220))
                    return available
                }
            }
        }

        // The team asks something ("Have you been rescued?"): bring the answer into view.
        LaunchedEffect(rescue?.question, rescue?.status) {
            if (rescue?.question != null || rescue?.status in setOf("on_scene", "searching")) {
                if (stop == Stop.PEEK) go(Stop.HALF)
                content.scrollTo(0)
            }
        }

        // ---------- map (behind everything) ----------
        val mapContent = remember(area, routePts, oldRoute, me, shelterId, shelterKind) {
            val pts = ArrayList<MapPoint>()
            // only the shelters open for this emergency (the server filters); icon by kind: house / opened building / tent
            area.shelters.forEach {
                pts += MapPoint(shelterIcon(it.kind, it.status, it.id == shelterId), it.lat, it.lon, it.name,
                    "${shelterKindText(it.kind)} · ${it.free} of ${it.capacity} places free · ${fmt(it.km, 1)} km")
            }
            if (shelterId != null && area.shelters.none { it.id == shelterId } && shelterPt != null)
                pts += MapPoint(shelterIcon(shelterKind, mine = true), shelterPt[1], shelterPt[0], shelterName ?: "Your shelter", "Your shelter")
            area.sensors.filter { it.status == "flooded" }.forEach { pts += MapPoint("sensor", it.lat, it.lon, it.name, "Water sensor: road flooded", "WARNING") }
            area.reports.forEach { pts += MapPoint("report", it.lat, it.lon, it.name.replace('_', ' ').replaceFirstChar(Char::uppercase), "Verified report") }
            me?.let { pts += MapPoint("me", it.first, it.second, "You", "Shared only during this emergency") }
            MapContent(
                points = pts,
                zones = area.hazards.map { MapZone(it.ring, it.severity, it.name.ifBlank { "Danger zone" }, it.kind) },
                roads = area.roads.map { MapRoad(it.points, it.status, roadTitle(it.name, it.status, it.cause), it.closed, it.cause) },
                route = routePts, oldRoute = oldRoute, emergencyZone = area.emergencyZone,
            )
        }
        val sheetDp = with(density) { (hPx - topOf(stop)).toDp() }.value.toInt()
        val focusPts = when (camera) {
            "me" -> listOfNotNull(me?.let { doubleArrayOf(it.second, it.first) })
            else -> buildList { addAll(routePts); addAll(oldRoute); shelterPt?.let { add(it) }; me?.let { add(doubleArrayOf(it.second, it.first)) } }
        }.ifEmpty { listOfNotNull(me?.let { doubleArrayOf(it.second, it.first) }) }.ifEmpty { listOf(doubleArrayOf(80.2, 13.0)) }
        val focus = MapFocus("$camera-$cameraTick-${routePts.size}-$shelterId", focusPts, if (camera == "me") 16.0 else 14.0,
            padTopDp = 56 + 24, padBottomDp = (sheetDp + 24).coerceAtMost((fullH.value * 0.6f).toInt()))
        AppMap(mapContent, dark = true, focus = focus, modifier = Modifier.fillMaxSize()) { tap = it }

        // ---------- top: status strip, permission banner, tapped item ----------
        Column(Modifier.fillMaxWidth()) {
            StatusStrip(state.emergency?.name ?: "Emergency", link, vm.helpActive, stripH)
            if (!hasLocation) Banner(P.amber, "Allow location so rescue teams can find you (only during this emergency).", "Allow") {
                askLocation.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
            }
            tap?.let { t ->
                Row(Modifier.padding(12.dp).fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(P.surface)
                    .border(1.dp, P.line, RoundedCornerShape(14.dp)).padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(t.title, style = MaterialTheme.typography.titleSmall, color = P.ink)
                        if (t.subtitle.isNotBlank()) Text(t.subtitle, style = MaterialTheme.typography.bodySmall, color = P.muted)
                    }
                    t.level?.let { LevelPill(it) }
                    Icon(Icons.Outlined.Close, "Close", tint = P.muted, modifier = Modifier.padding(start = 6.dp).clickable { tap = null })
                }
            }
        }

        // ---------- map buttons, just above the sheet ----------
        val btnY = with(density) { (sheetTop.value - 120.dp.toPx()).coerceAtLeast(stripPx + 8.dp.toPx()).roundToInt() }
        Column(Modifier.align(Alignment.TopEnd).offset { IntOffset(0, btnY) }.padding(end = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            SmallFloatingActionButton(onClick = { camera = "me"; cameraTick++ }, containerColor = P.surface, contentColor = P.blue) {
                Icon(Icons.Outlined.MyLocation, stringResource(R.string.recenter_me))
            }
            SmallFloatingActionButton(onClick = { camera = "route"; cameraTick++ }, containerColor = P.surface, contentColor = P.blue) {
                Icon(Icons.Outlined.Route, stringResource(R.string.whole_route))
            }
        }

        // ---------- the sheet ----------
        Column(
            Modifier.offset { IntOffset(0, sheetTop.value.roundToInt()) }.fillMaxWidth().height(fullH - stripH)
                .clip(RoundedCornerShape(topStart = 22.dp, topEnd = 22.dp)).background(P.surface)
                .border(1.dp, P.line, RoundedCornerShape(topStart = 22.dp, topEnd = 22.dp))
                .nestedScroll(sheetConnection),
        ) {
            Column(Modifier.fillMaxSize().verticalScroll(content).padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Box(Modifier.fillMaxWidth().clickable { go(if (stop == Stop.FULL) Stop.HALF else Stop.FULL) }.padding(vertical = 10.dp),
                    contentAlignment = Alignment.Center) {
                    Box(Modifier.width(40.dp).height(4.dp).clip(RoundedCornerShape(2.dp)).background(P.faint))
                }
                // Inside a shelter the order is done for this person: the shelter card takes over.
                if (state.atShelter == null) state.evac?.let { e -> EvacBanner(e, { vm.repo.serverNowMs() }) { camera = "route"; cameraTick++; go(Stop.PEEK) } }
                BroadcastBanner(state.broadcasts, vm.broadcastDismissed, { vm.broadcastSeen(it) }, { vm.dismissBroadcast(it) })
                state.atShelter?.let { at ->
                    AtShelterCard(at, state.roles, { id, yes -> vm.answerRole(id, yes) }, { k, t -> vm.shelterRequest(k, t) }, { vm.checkout() })
                }
                RescueCard(rescue, vm.helpActive, vm.repo.prefs.helpSentAt, vm.repo.prefs.helpSupersedes, link.receiptAt,
                    onReply = { k, reason, people, note -> vm.rescueReply(k, reason, people, note) },
                    onOpenThread = { showThread = true })
                notice?.let {
                    // A fresh notice is the big amber banner; after 30 min it shrinks to one line (tap to read).
                    val at = if (sr != null) sr.receivedAt else org.surakshasetu.app.data.isoMs(state.notice?.at)?.let { ms ->
                        System.currentTimeMillis() - (vm.repo.serverNowMs() - ms) } ?: System.currentTimeMillis()
                    val old = System.currentTimeMillis() - at > 30 * 60_000L
                    var open by remember(it) { mutableStateOf(false) }
                    if (old && !open) Text("${it.substringBefore(":").take(40)} · ${timeAgo(at)} · tap to read", color = P.amber,
                        style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(P.amberSoft).clickable { open = true }
                            .padding(horizontal = 12.dp, vertical = 8.dp))
                    else Text(it, color = Color.Black, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodyMedium,
                        modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(P.amber).clickable { open = false }.padding(12.dp))
                }
                if (state.fromSms) Text("Emergency alert received by SMS. Details load when the network returns.", color = Color.Black,
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(P.blue).padding(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    BigAction("I'M SAFE", P.green, Icons.Outlined.CheckCircle, Modifier.weight(1f)) { vm.safe() }
                    BigAction("NEED HELP", P.red, Icons.Outlined.Warning, Modifier.weight(1f)) { dialog = "help" }
                }
                // One-line summary (always visible at peek); not needed once checked in somewhere
                if (state.atShelter == null) Row(Modifier.fillMaxWidth().clickable { go(Stop.HALF) }, verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Outlined.NearMe, null, tint = P.green, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(8.dp))
                    Text(
                        when {
                            shelterName == null -> stringResource(R.string.shelter_assigning)
                            walkMin > 0 -> stringResource(R.string.shelter_summary, shelterName, km(routeM.toDouble()), walkMin)
                            routeM > 0 -> stringResource(R.string.shelter_summary_short, shelterName, km(routeM.toDouble()))
                            else -> shelterName
                        },
                        style = MaterialTheme.typography.titleSmall, color = P.ink, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    )
                }
                if (state.atShelter == null) ShelterPanel(shelterName, shelterKind, routeM, if (sr == null) state.route?.timeS else null, free,
                    state.route?.streets?.takeIf { sr == null } ?: emptyList(), state.shelter?.phone,
                    reached, onReached = { shelterId?.let { vm.reached(it) } })
                SheetButton(Icons.Outlined.ReportProblem, "Report what you see", "Flooded road, landslide, fallen tree, people trapped...") { dialog = "report" }
                if (state.family.isNotEmpty()) FamilyStrip(state.family)
                Eyebrow("One-tap calls")
                CallStrip()
                Text(
                    when {
                        offline.done -> "Offline map saved on this phone."
                        offline.active -> "Saving the offline map... ${offline.percent} %"
                        else -> "Location is shared with rescue teams only during this emergency."
                    },
                    style = MaterialTheme.typography.bodySmall, color = P.muted,
                )
                TextButton(onClick = onNormal) { Text("Switch to normal mode", color = P.muted) }
                Spacer(Modifier.height(40.dp))
            }
        }

        // Snackbars sit just above the sheet
        // Just above the sheet; with the sheet at full height, at the bottom of the screen instead.
        val snackY = with(density) {
            val above = sheetTop.value - 80.dp.toPx()
            (if (above < stripPx + 8.dp.toPx()) hPx - 96.dp.toPx() else above).roundToInt()
        }
        SnackbarHost(snackbar, Modifier.align(Alignment.TopCenter).offset { IntOffset(0, snackY) }.padding(horizontal = 12.dp))
    }

    rescue?.takeIf { showThread }?.let { r -> RescueThread(r, onSend = { vm.rescueMessage(it) }, onClose = { showThread = false }) }

    when (dialog) {
        "help" -> HelpFlow(onDismiss = { dialog = null }) { what, people, note -> dialog = null; vm.help(what, people, note) }
        "report" -> ReportFlow(onDismiss = { dialog = null }) { kind, people, note -> dialog = null; vm.report(kind, people, note) }
    }

    // "Have you reached the shelter?" within 150 m and not confirmed yet.
    if (near && !reached && state.atShelter == null && shelterId != null && reachedDismissed != shelterId) {
        AlertDialog(
            onDismissRequest = { reachedDismissed = shelterId },
            title = { Text("Have you reached the shelter?") },
            text = { Text("You are near $shelterName. Confirm when you are inside, so officials know you are safe.") },
            confirmButton = { Button(onClick = { vm.reached(shelterId) }) { Text("Yes, I am inside") } },
            dismissButton = { TextButton(onClick = { reachedDismissed = shelterId }) { Text("Not yet") } },
        )
    }
}

private fun roadTitle(name: String?, status: String, cause: String?): String {
    val what = when (status) { "flooded" -> "Flooded"; "risky" -> "Risky"; else -> "Blocked" }
    val why = cause?.takeIf { it != "other" && it != "flooding" }?.replace('_', ' ')?.let { " ($it)" } ?: ""
    return "$what: ${name ?: "road"}$why"
}

/** One compact strip (≤ 56 dp): EMERGENCY + name, then link state (coloured), battery, last report, queued, help sent. */
@Composable
private fun StatusStrip(name: String, l: Repo.LinkStatus, helpActive: Boolean, height: androidx.compose.ui.unit.Dp) {
    Column(Modifier.fillMaxWidth().height(height).background(Color(0xFF0B1220)).padding(horizontal = 14.dp, vertical = 6.dp),
        verticalArrangement = Arrangement.Center) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.strip_emergency), color = Color.White, fontWeight = FontWeight.Bold, fontSize = 11.sp, letterSpacing = 1.sp,
                modifier = Modifier.clip(RoundedCornerShape(4.dp)).background(P.red).padding(horizontal = 6.dp, vertical = 1.dp))
            Spacer(Modifier.width(8.dp))
            Text(name, color = Color.White, fontWeight = FontWeight.Bold, fontSize = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f))
            if (helpActive) Text(stringResource(R.string.help_sent_chip).substringBefore(" ·"), color = Color.White, fontSize = 11.sp,
                fontWeight = FontWeight.Bold, modifier = Modifier.clip(RoundedCornerShape(50)).background(P.red).padding(horizontal = 8.dp, vertical = 2.dp))
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            val (txt, col) = when (l.online) {
                true -> stringResource(R.string.link_online) to Color(0xFF22C55E)
                false -> if (l.lastUpVia == "sms") stringResource(R.string.link_sms) to Color(0xFFFBBF24)
                         else stringResource(R.string.link_offline) to Color(0xFF94A3B8)
                null -> stringResource(R.string.link_connecting) to Color(0xFF94A3B8)
            }
            Box(Modifier.size(7.dp).clip(RoundedCornerShape(50)).background(col))
            Spacer(Modifier.width(5.dp))
            Text(txt, color = col, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
            val rest = buildList {
                l.battery?.let { add("$it %") }
                if (l.lastUpAt > 0) add(timeAgo(l.lastUpAt))
                if (l.smsError != null) add(stringResource(R.string.link_sms_failed, l.smsError))
                else if (l.lastUpVia == "sms" && l.awaitingReceipt) add(stringResource(R.string.link_waiting_receipt))
                else if (l.lastUpVia == "sms" && l.receiptAt >= l.lastUpAt && l.receiptAt > 0) add(stringResource(R.string.link_delivered))
                if (l.queued > 0) add(androidx.compose.ui.res.stringResource(R.string.link_queued, l.queued))
            }.joinToString(" · ")
            if (rest.isNotEmpty()) Text(" · $rest", color = Color(0xFFCBD5E1), fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
private fun Banner(c: Color, text: String, action: String? = null, onAction: (() -> Unit)? = null) {
    Row(Modifier.padding(start = 12.dp, end = 12.dp, top = 10.dp).fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(c)
        .padding(horizontal = 12.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(text, color = Color.Black, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
        if (action != null && onAction != null) TextButton(onClick = onAction) { Text(action, color = Color.Black, fontWeight = FontWeight.Bold) }
    }
}

@Composable
private fun BigAction(text: String, color: Color, icon: ImageVector, modifier: Modifier, onClick: () -> Unit) {
    Button(onClick = onClick, modifier = modifier.height(92.dp), shape = RoundedCornerShape(18.dp),
        colors = ButtonDefaults.buttonColors(containerColor = color, contentColor = Color.White), contentPadding = PaddingValues(8.dp)) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Icon(icon, null, modifier = Modifier.size(28.dp))
            Text(text, fontSize = 19.sp, fontWeight = FontWeight.ExtraBold)
        }
    }
}

@Composable
private fun ShelterPanel(
    name: String?, kind: String, routeM: Long, timeS: Long?, free: Int?, streets: List<String>, phone: String?, reached: Boolean, onReached: () -> Unit,
) {
    val ctx = LocalContext.current
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(P.surface2).border(1.dp, P.line, RoundedCornerShape(16.dp)).padding(14.dp)) {
        Eyebrow("Your shelter")
        if (name == null) {
            Text("Being assigned. Stay where you are safe; this updates by itself.", style = MaterialTheme.typography.bodyLarge, color = P.ink)
            return@Column
        }
        Text(name, style = MaterialTheme.typography.titleLarge, color = P.ink)
        Row(Modifier.padding(top = 2.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(painterResource(if (kind == "camp") R.drawable.map_tent else R.drawable.map_house), null, tint = P.green,
                modifier = Modifier.size(15.dp))
            Spacer(Modifier.width(5.dp))
            Text(stringResource(shelterKindRes(kind)), style = MaterialTheme.typography.bodySmall, color = P.ink2)
        }
        if (kind == "camp") Text(stringResource(R.string.camp_notice), style = MaterialTheme.typography.bodySmall, color = P.amber,
            modifier = Modifier.padding(top = 2.dp))
        Row(Modifier.padding(top = 4.dp).horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            if (routeM > 0) Pill(km(routeM.toDouble()), P.blue, P.blueSoft, icon = Icons.Outlined.NearMe)
            if (timeS != null && timeS > 0) Pill("~${timeS / 60} min walk", P.blue, P.blueSoft)
            free?.let { Pill("$it places free", if (it > 20) P.green else P.amber, if (it > 20) P.greenSoft else P.amberSoft) }
            if (reached) Pill("Checked in", P.green, P.greenSoft, icon = Icons.Outlined.CheckCircle)
        }
        if (streets.isNotEmpty()) Text("Via ${streets.distinct().take(3).joinToString(", ")}", style = MaterialTheme.typography.bodySmall, color = P.muted,
            modifier = Modifier.padding(top = 6.dp))
        Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (!reached) Button(onClick = onReached, shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(containerColor = P.blue)) { Text("I have reached") }
            phone?.takeIf { it.isNotBlank() }?.let { ph ->
                Button(onClick = { call(ctx, ph) }, shape = RoundedCornerShape(12.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = P.surface, contentColor = P.ink)) {
                    Icon(Icons.Outlined.Call, null, Modifier.size(16.dp)); Text(" Call shelter")
                }
            }
        }
    }
}

@Composable
private fun SheetButton(icon: ImageVector, title: String, sub: String, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(P.amberSoft).border(1.dp, P.amber.copy(alpha = 0.4f), RoundedCornerShape(16.dp))
        .clickable(onClick = onClick).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = P.amber, modifier = Modifier.size(26.dp))
        Spacer(Modifier.width(12.dp))
        Column {
            Text(title, style = MaterialTheme.typography.titleMedium, color = P.ink)
            Text(sub, style = MaterialTheme.typography.bodySmall, color = P.muted)
        }
    }
}

@Composable
private fun FamilyStrip(family: List<org.surakshasetu.app.data.FamilyStatus>) {
    Eyebrow("Your family")
    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        family.forEach { f ->
            val (t, lvl) = statusText(f.status, f.shelter)
            Column(Modifier.clip(RoundedCornerShape(14.dp)).background(levelSoft(lvl)).padding(horizontal = 12.dp, vertical = 8.dp)) {
                Text(f.name, style = MaterialTheme.typography.titleSmall, color = P.ink)
                Text(t, style = MaterialTheme.typography.bodySmall, color = levelColor(lvl), fontWeight = FontWeight.SemiBold)
            }
        }
    }
}

// ---------- NEED HELP: what -> how many -> hold to send ----------

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun HelpFlow(onDismiss: () -> Unit, onSend: (String, Int, String) -> Unit) {
    var what by rememberSaveable { mutableStateOf<String?>(null) }
    var people by rememberSaveable { mutableIntStateOf(1) }
    var note by rememberSaveable { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = P.surface,
        title = { Text(if (what == null) "What is wrong?" else "Send the help request", color = P.ink) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                if (what == null) {
                    listOf(
                        Triple("trapped", "Trapped", Icons.Outlined.House), Triple("water rising", "Water rising", Icons.Outlined.Water),
                        Triple("medical", "Medical emergency", Icons.Outlined.MedicalServices), Triple("other", "Other danger", Icons.Outlined.HelpOutline),
                    ).forEach { (k, l, ic) ->
                        Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(P.surface2).border(1.dp, P.line, RoundedCornerShape(14.dp))
                            .clickable { what = k }.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                            Icon(ic, null, tint = P.red); Spacer(Modifier.width(12.dp))
                            Text(l, style = MaterialTheme.typography.titleMedium, color = P.ink)
                        }
                    }
                } else {
                    Text("How many people need help?", color = P.ink2)
                    Stepper(people) { people = it }
                    OutlinedTextField(note, { note = it.take(70) }, Modifier.fillMaxWidth(), label = { Text("Anything else (optional)") },
                        placeholder = { Text("e.g. elderly on 1st floor, water at chest") })
                    Text("Rescue teams get your location. Works by SMS if there is no internet.", style = MaterialTheme.typography.bodySmall, color = P.muted)
                    HoldButton("HOLD TO SEND HELP", P.red, Modifier.fillMaxWidth()) { onSend(what!!, people, note) }
                }
            }
        },
        confirmButton = {},
        dismissButton = { TextButton(onClick = { if (what != null) what = null else onDismiss() }) { Text(if (what != null) "Back" else "Cancel") } },
    )
}

@Composable
internal fun Stepper(value: Int, onChange: (Int) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        StepBtn("−") { onChange((value - 1).coerceAtLeast(1)) }
        Text("$value", style = MaterialTheme.typography.headlineMedium, color = P.ink, modifier = Modifier.width(64.dp), textAlign = TextAlign.Center)
        StepBtn("+") { onChange((value + 1).coerceAtMost(99)) }
    }
}

@Composable
private fun StepBtn(t: String, onClick: () -> Unit) {
    Box(Modifier.size(48.dp).clip(RoundedCornerShape(14.dp)).background(P.surface2).border(1.dp, P.line, RoundedCornerShape(14.dp))
        .clickable(onClick = onClick), contentAlignment = Alignment.Center) { Text(t, fontSize = 22.sp, color = P.ink) }
}

// ---------- REPORT what you see ----------

private val REPORT_OPTIONS = listOf(
    Triple(1, "Flooded road", Icons.Outlined.Flood), Triple(2, "Landslide", Icons.Outlined.Landslide),
    Triple(3, "Fallen tree / obstacle", Icons.Outlined.Forest), Triple(4, "Building collapse", Icons.Outlined.House),
    Triple(5, "Fire", Icons.Outlined.LocalFireDepartment), Triple(6, "Live electric wire", Icons.Outlined.Bolt),
    Triple(7, "People trapped", Icons.Outlined.Groups), Triple(8, "Other", Icons.Outlined.ReportProblem),
)

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ReportFlow(onDismiss: () -> Unit, onSend: (Int, Int, String) -> Unit) {
    var kind by rememberSaveable { mutableStateOf<Int?>(null) }
    var people by rememberSaveable { mutableIntStateOf(1) }
    var note by rememberSaveable { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = P.surface,
        title = { Text("What do you see?", color = P.ink) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp), maxItemsInEachRow = 2) {
                    REPORT_OPTIONS.forEach { (k, l, ic) ->
                        val on = kind == k
                        Column(Modifier.weight(1f).clip(RoundedCornerShape(14.dp)).background(if (on) P.amberSoft else P.surface2)
                            .border(if (on) 2.dp else 1.dp, if (on) P.amber else P.line, RoundedCornerShape(14.dp))
                            .clickable { kind = k }.padding(10.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                            Icon(ic, null, tint = if (on) P.amber else P.muted)
                            Text(l, style = MaterialTheme.typography.bodySmall, color = P.ink, textAlign = TextAlign.Center, maxLines = 2)
                        }
                    }
                }
                if (kind == 7) { Text("How many people?", color = P.ink2); Stepper(people) { people = it } }
                OutlinedTextField(note, { note = it.take(100) }, Modifier.fillMaxWidth(), label = { Text("Details (optional)") },
                    placeholder = { Text("e.g. knee-deep, near the bus stop") })
                Text("Sent with your current location. Officials check it and can close the road for everyone.",
                    style = MaterialTheme.typography.bodySmall, color = P.muted)
            }
        },
        confirmButton = {
            Button(onClick = { onSend(kind!!, if (kind == 7) people else 0, note) }, enabled = kind != null,
                colors = ButtonDefaults.buttonColors(containerColor = P.amber, contentColor = Color.Black)) { Text("Send report") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}
