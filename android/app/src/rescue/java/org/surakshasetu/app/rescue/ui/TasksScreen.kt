package org.surakshasetu.app.rescue.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Assignment
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material.icons.outlined.Hearing
import androidx.compose.material.icons.outlined.Sms
import androidx.compose.material.icons.outlined.Warning
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.surakshasetu.app.rescue.data.TeamLogic
import org.surakshasetu.app.rescue.data.TeamOutbox
import org.surakshasetu.app.rescue.data.TeamTask
import org.surakshasetu.app.ui.theme.AppCard
import org.surakshasetu.app.ui.theme.EmptyState
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.Pill
import org.surakshasetu.app.wire.Fix

/** The team's tasks, highest priority first; finished ones folded at the bottom. */
@Composable
fun TasksScreen(vm: RescueViewModel, onOpen: (Long) -> Unit) {
    val state by vm.state.collectAsStateWithLifecycle()
    val items by vm.items.collectAsStateWithLifecycle()
    val here by vm.here.collectAsStateWithLifecycle()
    var showDone by rememberSaveable { mutableStateOf(false) }
    val now = rememberTick(1000).let { vm.repo.serverNowMs() }
    val active = state.activeTasks
    val done = state.tasks.filter { !it.active }

    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        state.emergency?.let { e ->
            item { Text(e.name, color = P.red, fontWeight = FontWeight.Bold, fontSize = 15.sp) }
        }
        if (active.isEmpty()) item {
            AppCard {
                EmptyState(Icons.AutoMirrored.Outlined.Assignment, "No task assigned to your team",
                    if (state.team?.status == "off_duty") "Your team is off duty. Set it to Available in the Team tab to get tasks."
                    else "Stay available. A new task appears here at once, with a notification (also by SMS when there is no data).")
            }
        }
        items(active, key = { it.id }) { t -> TaskCard(t, items, here, now) { onOpen(t.id) } }
        if (done.isNotEmpty()) {
            item {
                Text(if (showDone) "Hide finished tasks (${done.size})" else "Show finished tasks (${done.size})", color = P.blue,
                    fontWeight = FontWeight.SemiBold, fontSize = 16.sp,
                    modifier = Modifier.fillMaxWidth().clickable { showDone = !showDone }.padding(12.dp))
            }
            if (showDone) items(done, key = { "d${it.id}" }) { t -> TaskCard(t, items, here, now) { onOpen(t.id) } }
        }
    }
}

@Composable
fun TaskCard(t: TeamTask, items: List<TeamOutbox.Item>, here: Fix?, now: Long, onClick: () -> Unit) {
    val (status, pending) = TeamLogic.effectiveStatus(t, items)
    AppCard(onClick = onClick, tint = if (t.reply?.negative == true && t.active) P.redSoft else null) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Pill(if (t.isZone) "ZONE SWEEP" else "PEOPLE", if (t.isZone) P.amber else P.red)
            Spacer(Modifier.width(8.dp))
            StatusChip(status, TeamLogic.statusLabel(status), pending = pending != null)
            Spacer(Modifier.weight(1f))
            Text("P ${t.priority.toInt()}", color = P.ink2, fontWeight = FontWeight.Bold, fontSize = 15.sp)
        }
        Gap(8)
        Text(t.label, style = MaterialTheme.typography.titleLarge, color = P.ink, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Gap(4)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.Groups, null, tint = P.muted, modifier = Modifier.padding(end = 4.dp))
            Text(buildString {
                append(t.peopleCount).append(if (t.peopleCount == 1) " person" else " people")
                if (t.households > 1) append(" · ").append(t.households).append(" households")
                here?.let { append(" · ").append(dist(TeamLogic.distanceM(it.lat, it.lon, t.lat, t.lon))).append(" away") }
            }, color = P.ink2, fontSize = 15.sp)
        }
        t.reply?.let { r ->
            Gap(6)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(if (r.negative) Icons.Outlined.Warning else Icons.Outlined.Hearing, null, tint = if (r.negative) P.red else P.green)
                Spacer(Modifier.width(6.dp))
                Text(TeamLogic.replyText(r), color = if (r.negative) P.red else P.green, fontWeight = FontWeight.Bold, fontSize = 15.sp)
            }
        }
        val answered = t.reply != null && t.question != null && t.reply.atMs >= t.question.askedAtMs
        if (status == "searching" && t.question != null && t.question.deadlineMs > 0 && !answered) {
            Gap(6)
            val left = t.question.deadlineMs - now
            Text(if (left > 0) "Waiting for a reply: ${mmss(left)} left" else if (TeamLogic.dismissAllowed(t, now)) "No reply: you may dismiss" else "Wait over",
                color = P.amber, fontWeight = FontWeight.Bold, fontSize = 15.sp)
        }
        if (t.fromSms) {
            Gap(6)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.Sms, null, tint = P.amber)
                Spacer(Modifier.width(6.dp))
                Text("Assigned by SMS. Details when data is back.", color = P.amber, fontSize = 14.sp)
            }
        }
        val last = t.messages.lastOrNull()
        if (last != null) {
            Gap(6)
            Text("${last.name.ifBlank { TeamLogic.fromLabel(last.from) }}: ${last.text}", color = P.muted, fontSize = 14.sp, maxLines = 1,
                overflow = TextOverflow.Ellipsis)
        }
    }
}
