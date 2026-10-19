package org.surakshasetu.app.rescue.ui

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
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.outlined.Block
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.DirectionsBoat
import androidx.compose.material.icons.outlined.DirectionsCar
import androidx.compose.material.icons.automirrored.outlined.DirectionsWalk
import androidx.compose.material.icons.outlined.DoNotDisturbOn
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material.icons.outlined.HourglassTop
import androidx.compose.material.icons.outlined.LocationOn
import androidx.compose.material.icons.outlined.Navigation
import androidx.compose.material.icons.outlined.PersonSearch
import androidx.compose.material.icons.outlined.Sms
import androidx.compose.material.icons.outlined.SupportAgent
import androidx.compose.material.icons.outlined.ThumbUp
import androidx.compose.material.icons.outlined.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.surakshasetu.app.map.AppMap
import org.surakshasetu.app.map.MapContent
import org.surakshasetu.app.map.MapFocus
import org.surakshasetu.app.map.MapPoint
import org.surakshasetu.app.rescue.data.DropOff
import org.surakshasetu.app.rescue.data.Person
import org.surakshasetu.app.rescue.data.TeamLogic
import org.surakshasetu.app.rescue.data.TeamLogic.A_ACCEPT
import org.surakshasetu.app.rescue.data.TeamLogic.A_BACKUP
import org.surakshasetu.app.rescue.data.TeamLogic.A_CANT_REACH
import org.surakshasetu.app.rescue.data.TeamLogic.A_DISMISS
import org.surakshasetu.app.rescue.data.TeamLogic.A_EN_ROUTE
import org.surakshasetu.app.rescue.data.TeamLogic.A_NOT_FOUND
import org.surakshasetu.app.rescue.data.TeamLogic.A_ON_SCENE
import org.surakshasetu.app.rescue.data.TeamLogic.A_RESCUED
import org.surakshasetu.app.rescue.data.TeamTask
import org.surakshasetu.app.ui.theme.AppCard
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.Pill
import org.surakshasetu.app.ui.theme.call

/**
 * One task: map (team, people, route), the person's reply, the "can you see the team?" countdown,
 * the status buttons for the next step, the people (needs, medical notes, last fix, battery, call)
 * and the thread.
 */
@Composable
fun TaskScreen(vm: RescueViewModel, taskId: Long, onBack: () -> Unit, onThread: () -> Unit) {
    val state by vm.state.collectAsStateWithLifecycle()
    val items by vm.items.collectAsStateWithLifecycle()
    val here by vm.here.collectAsStateWithLifecycle()
    val routes by vm.routes.collectAsStateWithLifecycle()
    val link by vm.link.collectAsStateWithLifecycle()
    val task = state.tasks.firstOrNull { it.id == taskId }
    val team = state.team
    val boat = team?.kind == "boat"
    var profile by rememberSaveable { mutableStateOf(if (boat) "boat" else vm.repo.prefs.routeProfile.ifBlank { if (team?.kind == "foot") "foot" else "car" }) }
    // Refetch the route when the team has moved ~500 m (and on open / profile change).
    val cell = here?.let { "${(it.lat * 200).toInt()}:${(it.lon * 200).toInt()}" }
    LaunchedEffect(taskId, profile, cell) { if (task != null && !task.fromSms) vm.loadRoute(taskId, profile) }
    val now = rememberTick(1000).let { vm.repo.serverNowMs() }

    var dialog by remember { mutableStateOf<String?>(null) }

    Column(Modifier.fillMaxSize().background(P.bg)) {
        Row(Modifier.fillMaxWidth().background(P.surface).padding(horizontal = 4.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onBack, modifier = Modifier.size(56.dp)) { Icon(Icons.AutoMirrored.Outlined.ArrowBack, "Back", tint = P.ink, modifier = Modifier.size(28.dp)) }
            Column(Modifier.weight(1f)) {
                Text(task?.label ?: "Task $taskId", style = MaterialTheme.typography.titleLarge, color = P.ink, maxLines = 1)
                if (task != null) Text("${if (task.isZone) "Zone sweep" else "People near each other"} · priority ${task.priority.toInt()}",
                    color = P.muted, fontSize = 13.sp)
            }
            IconButton(onClick = onThread, modifier = Modifier.size(56.dp)) { Icon(Icons.AutoMirrored.Outlined.Chat, "Messages", tint = P.blue, modifier = Modifier.size(28.dp)) }
        }
        LinkStrip(link)
        if (task == null) {
            // Finished tasks leave the team's state: say how this one ended if it was our doing.
            val last = items.lastOrNull { it.task == taskId && it.kind == org.surakshasetu.app.rescue.data.TeamOutbox.KIND_ACTION &&
                it.state == org.surakshasetu.app.rescue.data.TeamOutbox.DELIVERED }
            Centered(when (last?.action) {
                TeamLogic.A_DISMISS -> "You dismissed this SOS. The task is closed and logged for the officials."
                TeamLogic.A_RESCUED -> "Rescue reported and the task is finished (the person confirmed it, or the command center closed it)."
                TeamLogic.A_CANT_REACH -> "Handed back to the command center: another team is being found."
                else -> "This task is no longer with your team (finished, reassigned or removed by the command center)."
            })
            return@Column
        }
        val (status, pending) = TeamLogic.effectiveStatus(task, items)
        val route = routes["$taskId:$profile"]

        // ---------- map ----------
        val points = buildList {
            task.people.filter { it.hasFix }.forEach { p ->
                val old = now - p.fixAtMs > 30 * 60_000L
                add(MapPoint(if (old) "person_stale" else "person", p.fixLat!!, p.fixLon!!, p.name, "Last fix ${ago(p.fixAtMs, now)}", id = "p${p.id}"))
            }
            if (task.people.none { it.hasFix }) add(MapPoint(if (task.isZone) "cyclone" else "person", task.lat, task.lon, task.label, "Task location"))
            here?.let { add(MapPoint("me", it.lat, it.lon, team?.name ?: "You")) }
        }
        val line = route?.points?.takeIf { it.size >= 2 } ?: if (boat && here != null) listOf(doubleArrayOf(here!!.lon, here!!.lat), doubleArrayOf(task.lon, task.lat)) else emptyList()
        val content = remember(points, line, state.emergency) {
            MapContent(points = points, route = line, emergencyZone = state.emergency?.zone ?: emptyList())
        }
        val focus = remember(taskId, here == null) {
            MapFocus("task:$taskId:${here == null}", points.map { doubleArrayOf(it.lon, it.lat) }, zoom = 15.0, padTopDp = 40, padBottomDp = 40)
        }
        Box(Modifier.fillMaxWidth().height(250.dp)) {
            AppMap(content, dark = false, focus = focus, modifier = Modifier.fillMaxSize())
        }
        // Route line: distance, time, profile switch (boat = straight line only)
        Row(Modifier.fillMaxWidth().background(P.surface).padding(horizontal = 12.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.Navigation, null, tint = P.blue)
            Spacer(Modifier.width(8.dp))
            val straight = here?.let { TeamLogic.distanceM(it.lat, it.lon, task.lat, task.lon) }
            Text(when {
                route != null && route.distanceM > 0 -> "${dist(route.distanceM)} · ~${(route.timeS / 60).toInt().coerceAtLeast(1)} min" +
                    (if (straight != null && !boat) " (straight ${dist(straight)})" else "")
                straight != null -> "Straight line ${dist(straight)}"
                else -> "Waiting for the team's location"
            }, color = P.ink, fontWeight = FontWeight.SemiBold, fontSize = 15.sp, modifier = Modifier.weight(1f))
            if (!boat) {
                ProfileChip(Icons.Outlined.DirectionsCar, profile == "car") { profile = "car"; vm.repo.prefs.routeProfile = "car" }
                Spacer(Modifier.width(6.dp))
                ProfileChip(Icons.AutoMirrored.Outlined.DirectionsWalk, profile == "foot") { profile = "foot"; vm.repo.prefs.routeProfile = "foot" }
            } else Icon(Icons.Outlined.DirectionsBoat, null, tint = P.blue)
        }

        // ---------- details ----------
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                StatusChip(status, TeamLogic.statusLabel(status), pending = pending != null)
                Spacer(Modifier.width(8.dp))
                Pill("${task.peopleCount} ${if (task.peopleCount == 1) "person" else "people"}", P.ink2, icon = Icons.Outlined.Groups)
            }
            if (pending != null) {
                Gap(6)
                Text("${TeamLogic.actionLabel(pending.action)}: ${itemState(pending)}", color = itemColor(pending), fontSize = 14.sp)
            }
            Gap(12)

            // The person's reply comes first: it changes what the team does next.
            task.reply?.let { r ->
                // A reply from before the current question (e.g. "can't see the team", then the team rescued them
                // and asked "have you been rescued?") is history: one grey line, not the red banner.
                if (task.question != null && r.atMs < task.question.askedAtMs) {
                    Text("Earlier reply: ${TeamLogic.replyText(r)} · ${clockTime(r.atMs)}", color = P.muted, fontSize = 14.sp); Gap(10)
                } else if (r.negative) Banner("STILL NEEDS HELP", TeamLogic.replyText(r) + " · ${clockTime(r.atMs)} (${ago(r.atMs, now)})" +
                    "\nCheck the newest location on the map.", P.red, P.redSoft, Icons.Outlined.Warning)
                else Banner("Reply from the person", TeamLogic.replyText(r) + " · ${ago(r.atMs, now)}", P.green, P.greenSoft, Icons.Outlined.ThumbUp)
                Gap(12)
            }

            val canDismiss = TeamLogic.dismissAllowed(task, now)
            if (status == "searching") { SearchCard(task, pending != null, now, canDismiss); Gap(12) }
            // The last action came back "not done": say why, right where the buttons are.
            items.lastOrNull { it.task == task.id && it.kind == org.surakshasetu.app.rescue.data.TeamOutbox.KIND_ACTION }
                ?.takeIf { it.state == org.surakshasetu.app.rescue.data.TeamOutbox.REFUSED &&
                    System.currentTimeMillis() - it.doneAt < 5 * 60_000L }?.let { r ->       // fresh news only
                    Banner("${TeamLogic.actionLabel(r.action)}: not done", r.error ?: "", P.red, P.redSoft, Icons.Outlined.Warning); Gap(12)
                }
            if (task.fromSms) { Banner("Assigned by SMS", "People, route and messages arrive with the next data sync.", P.amber, P.amberSoft, Icons.Outlined.Sms); Gap(12) }

            // ---------- the next step ----------
            val accepted = TeamLogic.accepted(task.id, items)
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                when (status) {
                    "assigned" -> {
                        if (!accepted) BigButton("ACCEPT TASK", P.blue, icon = Icons.Outlined.CheckCircle) { vm.act(A_ACCEPT, task.id) }
                        BigButton("ON THE WAY", P.blue, icon = Icons.Outlined.Navigation, filled = accepted) { vm.act(A_EN_ROUTE, task.id) }
                        BigButton("CAN'T REACH", P.red, icon = Icons.Outlined.Block, filled = false) { dialog = "cant_reach" }
                    }
                    "en_route" -> {
                        BigButton("ON SCENE", P.violet, icon = Icons.Outlined.LocationOn, sub = "We are at the location") { vm.act(A_ON_SCENE, task.id) }
                        BigButton("CAN'T REACH", P.red, icon = Icons.Outlined.Block, filled = false) { dialog = "cant_reach" }
                    }
                    "on_scene" -> {
                        BigButton("RESCUED PEOPLE", P.green, icon = Icons.Outlined.CheckCircle, sub = "How many, and where they are taken") { dialog = "rescued" }
                        BigButton("NOBODY FOUND", P.amber, icon = Icons.Outlined.PersonSearch, filled = false,
                            sub = "Asks the phone \"can you see the team?\", 10 min wait") { dialog = "not_found" }
                    }
                    "searching" -> {
                        BigButton("FOUND THEM: RESCUED", P.green, icon = Icons.Outlined.CheckCircle) { dialog = "rescued" }
                        BigButton("DISMISS SOS", P.red, icon = Icons.Outlined.DoNotDisturbOn, filled = false, enabled = canDismiss && pending == null,
                            sub = if (canDismiss) "No reply in 10 minutes: give the reason" else "Allowed only after 10 minutes with no reply") { dialog = "dismiss" }
                    }
                    "awaiting_confirm" -> Banner("Waiting for the person", "They are asked \"Have you been rescued?\". A NO brings the task back " +
                        "at top priority with the reason. A check-in at the drop-off shelter also closes it.", P.teal, P.surface2, Icons.Outlined.HourglassTop)
                    "open" -> Banner("Back with the command center", "The task is open again; a team is being found.", P.muted, P.surface2, Icons.Outlined.SupportAgent)
                    "closed" -> Banner("Closed", "This task is finished.", P.green, P.greenSoft, Icons.Outlined.CheckCircle)
                    else -> Banner(TeamLogic.statusLabel(status), "This task is finished. A new help request from these people opens a new task.",
                        P.muted, P.surface2, Icons.Outlined.DoNotDisturbOn)
                }
                if (task.active) BigButton("NEED BACKUP", P.amber, icon = Icons.Outlined.SupportAgent, filled = false) { dialog = "backup" }
            }

            // ---------- people ----------
            if (task.people.isNotEmpty()) {
                SectionTitle("People (${task.people.size})")
                task.people.forEach { PersonCard(it, here?.let { h -> h.lat to h.lon }, now); Gap(10) }
            } else if (task.peopleCount > 0) {
                SectionTitle("People")
                Text("${task.peopleCount} people. No app users with details in this task (zone sweep or keypad phones).", color = P.ink2)
            }

            if (task.reasons.isNotEmpty()) {
                SectionTitle("Why this task")
                task.reasons.forEach { Text("· $it", color = P.ink2, fontSize = 15.sp, modifier = Modifier.padding(vertical = 2.dp)) }
            }

            // ---------- thread preview ----------
            SectionTitle("Messages")
            val msgs = task.messages.takeLast(3)
            if (msgs.isEmpty()) Text("No messages yet.", color = P.muted)
            msgs.forEach { m -> Text("${m.name.ifBlank { TeamLogic.fromLabel(m.from) }} · ${clockTime(m.atMs)}: ${m.text}", color = P.ink2, fontSize = 15.sp,
                modifier = Modifier.padding(vertical = 3.dp)) }
            Gap(8)
            BigButton("OPEN MESSAGES", P.blue, icon = Icons.AutoMirrored.Outlined.Chat, filled = false) { onThread() }
            Gap(24)
        }
    }

    if (task != null) when (dialog) {
        "rescued" -> RescuedDialog(task, vm, onDismiss = { dialog = null }) { n, place -> vm.act(A_RESCUED, task.id, count = n, place = place); dialog = null }
        "not_found" -> ConfirmDialog("Nobody found?", "The person's phone is asked \"A rescue team is at your location. Can you see them?\". " +
            "Keep searching for 10 minutes. With no reply you may then dismiss the SOS.", "NOBODY FOUND", P.amber,
            onDismiss = { dialog = null }) { vm.act(A_NOT_FOUND, task.id); dialog = null }
        "dismiss" -> ReasonDialog("Dismiss this SOS", listOf(1 to "Nobody there and no reply", 2 to "Safe elsewhere (confirmed)",
            3 to "Duplicate request", 4 to "False alarm", 8 to "Other"), "DISMISS", P.red, onDismiss = { dialog = null }) { r, note ->
            vm.act(A_DISMISS, task.id, reason = r, note = note); dialog = null
        }
        "cant_reach" -> ReasonDialog("Can't reach the location", listOf(1 to "Road blocked", 2 to "Water too deep",
            3 to "Vehicle / boat problem", 8 to "Other"), "SEND", P.red, onDismiss = { dialog = null }) { r, note ->
            vm.act(A_CANT_REACH, task.id, reason = r, note = note); dialog = null
        }
        "backup" -> ConfirmDialog("Ask for backup?", "The command center gets an alert with this task and your location.", "NEED BACKUP", P.amber,
            onDismiss = { dialog = null }) { vm.act(A_BACKUP, task.id); dialog = null }
    }
}

@Composable
private fun ProfileChip(icon: androidx.compose.ui.graphics.vector.ImageVector, on: Boolean, onClick: () -> Unit) {
    Box(Modifier.size(44.dp).clip(RoundedCornerShape(12.dp)).background(if (on) P.blue else P.surface2).clickable(onClick = onClick),
        contentAlignment = Alignment.Center) {
        Icon(icon, null, tint = if (on) Color.White else P.ink2)
    }
}

/** "Can you see the team?" asked: the countdown to the server's deadline, then what the team may do. */
@Composable
private fun SearchCard(task: TeamTask, pending: Boolean, now: Long, canDismiss: Boolean) {
    val q = task.question
    when {
        // Answered after the question: the reply banner above says what to do; no countdown any more.
        q != null && task.reply != null && task.reply.atMs >= q.askedAtMs -> Banner("The person replied",
            if (task.reply.negative) "Keep searching: they cannot see you. Follow the reply above and the newest location."
            else "Follow the reply above.", P.amber, P.amberSoft, Icons.Outlined.HourglassTop)
        q == null || q.deadlineMs <= 0 -> Banner("Asking the person", if (pending) "\"Nobody found\" is on its way to the server. The 10-minute wait " +
            "starts when it arrives." else "The question is being sent to the person's phone.", P.amber, P.amberSoft, Icons.Outlined.HourglassTop)
        q.deadlineMs > now -> AppCard(tint = P.amberSoft) {
            Text("Waiting for a reply", color = P.amber, fontWeight = FontWeight.Bold, fontSize = 18.sp)
            Text(mmss(q.deadlineMs - now), color = P.ink, fontSize = 52.sp, fontWeight = FontWeight.Bold)
            Text("The phone was asked \"Can you see the team?\" at ${clockTime(q.askedAtMs)}. Keep searching and calling out. " +
                "SMS can take a few minutes each way.", color = P.ink2, fontSize = 15.sp)
        }
        canDismiss -> Banner("No reply in 10 minutes", "You may dismiss the SOS with a reason. It is logged and shown to officials.",
            P.red, P.redSoft, Icons.Outlined.HourglassTop)
        else -> Banner("Wait is over", if (task.reply != null) "The person replied: follow the reply above." else
            "Waiting for the server to confirm there was no reply.", P.amber, P.amberSoft, Icons.Outlined.HourglassTop)
    }
}

@Composable
private fun PersonCard(p: Person, here: Pair<Double, Double>?, now: Long) {
    val ctx = LocalContext.current
    AppCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(p.name, style = MaterialTheme.typography.titleLarge, color = P.ink)
                val who = listOfNotNull(p.age?.let { "$it yrs" }, p.gender?.replaceFirstChar(Char::uppercase), p.bloodGroup?.let { "Blood $it" })
                if (who.isNotEmpty()) Text(who.joinToString(" · "), color = P.ink2, fontSize = 15.sp)
            }
            if (!p.phone.isNullOrBlank()) {
                Box(Modifier.size(56.dp).clip(RoundedCornerShape(16.dp)).background(P.green).clickable { call(ctx, p.phone) },
                    contentAlignment = Alignment.Center) { Icon(Icons.Outlined.Call, "Call ${p.name}", tint = Color.White, modifier = Modifier.size(28.dp)) }
            }
        }
        if (p.needs.isNotEmpty()) {
            Gap(6)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) { p.needs.forEach { Pill(it, P.violet) } }
        }
        p.medicalNotes?.let { Gap(6); Text("Medical: $it", color = P.red, fontWeight = FontWeight.SemiBold, fontSize = 15.sp) }
        Gap(6)
        val fix = if (p.hasFix) buildString {
            append("Last location ").append(ago(p.fixAtMs, now))
            here?.let { append(" · ").append(dist(TeamLogic.distanceM(it.first, it.second, p.fixLat!!, p.fixLon!!))).append(" from you") }
        } else "No location from this phone"
        Text(fix, color = if (p.hasFix && now - p.fixAtMs > 30 * 60_000L) P.amber else P.ink2, fontSize = 14.sp)
        p.battery?.let { Text("Phone battery $it %", color = if (it < 15) P.red else P.muted, fontSize = 14.sp) }
        if (!p.phone.isNullOrBlank()) Text(p.phone, color = P.muted, fontSize = 14.sp)
    }
}

/** "Rescued n people", taken to which shelter (or not yet anywhere). Sends ACTION 4 with count + place. */
@Composable
private fun RescuedDialog(task: TeamTask, vm: RescueViewModel, onDismiss: () -> Unit, onSend: (Int, Long) -> Unit) {
    val drops by vm.dropOffs.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.loadDropOffs() }
    var n by remember { mutableIntStateOf(task.peopleCount.coerceAtLeast(1)) }
    var place by remember { mutableLongStateOf(0L) }
    val near = remember(drops, task.id) { drops.sortedBy { TeamLogic.distanceM(task.lat, task.lon, it.lat, it.lon) }.take(8) }
    AlertDialog(onDismissRequest = onDismiss, containerColor = P.surface,
        title = { Text("Rescued people", fontWeight = FontWeight.Bold) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Text("How many people are with the team?", color = P.ink2)
                Gap(8)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    StepButton("-") { if (n > 1) n-- }
                    Text("$n", fontSize = 40.sp, fontWeight = FontWeight.Bold, color = P.ink, modifier = Modifier.padding(horizontal = 24.dp))
                    StepButton("+") { if (n < 500) n++ }
                }
                if (task.peopleCount > 0 && n < task.peopleCount) Text("${task.peopleCount - n} still there: the task stays open for them.", color = P.amber)
                if (n > task.peopleCount && task.peopleCount > 0) Text("${n - task.peopleCount} more than expected (neighbours without the app).", color = P.ink2)
                Gap(12)
                Text("Taken to", color = P.ink2)
                Gap(6)
                DropRow("Not taken anywhere yet", null, place == 0L) { place = 0 }
                near.forEach { d -> DropRow(d.name, d, place == d.id, task) { place = d.id } }
                if (near.isEmpty()) Text("No shelter list saved yet (needs data once).", color = P.muted, fontSize = 13.sp)
            }
        },
        confirmButton = { BigButton("SEND: RESCUED $n", P.green, modifier = Modifier.padding(horizontal = 8.dp)) { onSend(n, place) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", fontSize = 16.sp) } })
}

@Composable
private fun DropRow(name: String, d: DropOff?, on: Boolean, task: TeamTask? = null, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp).clip(RoundedCornerShape(12.dp))
        .background(if (on) P.greenSoft else P.surface2).clickable(onClick = onClick).padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(name, color = P.ink, fontWeight = if (on) FontWeight.Bold else FontWeight.Normal, fontSize = 16.sp)
            if (d != null && task != null) Text(dist(TeamLogic.distanceM(task.lat, task.lon, d.lat, d.lon)) +
                (d.free?.let { " · $it places free" } ?: ""), color = P.muted, fontSize = 13.sp)
        }
        if (on) Icon(Icons.Outlined.CheckCircle, null, tint = P.green)
    }
}

@Composable
private fun StepButton(label: String, onClick: () -> Unit) {
    Box(Modifier.size(64.dp).clip(RoundedCornerShape(16.dp)).background(P.surface2).clickable(onClick = onClick), contentAlignment = Alignment.Center) {
        Text(label, fontSize = 32.sp, fontWeight = FontWeight.Bold, color = P.ink)
    }
}

@Composable
fun ConfirmDialog(title: String, text: String, button: String, color: Color, onDismiss: () -> Unit, onYes: () -> Unit) {
    AlertDialog(onDismissRequest = onDismiss, containerColor = P.surface,
        title = { Text(title, fontWeight = FontWeight.Bold) },
        text = { Text(text, fontSize = 16.sp, color = P.ink2) },
        confirmButton = { BigButton(button, color, modifier = Modifier.padding(horizontal = 8.dp)) { onYes() } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", fontSize = 16.sp) } })
}

/** A reason picker (codes from the contract). "Other" (8) needs a short text, sent in the NOTE field. */
@Composable
fun ReasonDialog(title: String, reasons: List<Pair<Int, String>>, button: String, color: Color, onDismiss: () -> Unit,
                 onSend: (Int, String) -> Unit) {
    var pick by remember { mutableIntStateOf(0) }
    var note by remember { mutableStateOf("") }
    AlertDialog(onDismissRequest = onDismiss, containerColor = P.surface,
        title = { Text(title, fontWeight = FontWeight.Bold) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                reasons.forEach { (code, label) ->
                    Row(Modifier.fillMaxWidth().padding(vertical = 3.dp).clip(RoundedCornerShape(12.dp))
                        .background(if (pick == code) color.copy(alpha = 0.15f) else P.surface2).clickable { pick = code }.padding(14.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        Text(label, color = P.ink, fontSize = 17.sp, fontWeight = if (pick == code) FontWeight.Bold else FontWeight.Normal,
                            modifier = Modifier.weight(1f))
                        if (pick == code) Icon(Icons.Outlined.CheckCircle, null, tint = color)
                    }
                }
                if (pick == 8 || pick == 1 || pick == 2) {
                    Gap(6)
                    OutlinedTextField(note, { note = it.take(100) }, label = { Text(if (pick == 8) "What happened (needed)" else "Details (optional)") },
                        modifier = Modifier.fillMaxWidth())
                }
            }
        },
        confirmButton = {
            BigButton(button, color, enabled = pick != 0 && (pick != 8 || note.isNotBlank()), modifier = Modifier.padding(horizontal = 8.dp)) {
                onSend(pick, note.trim())
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel", fontSize = 16.sp) } })
}
