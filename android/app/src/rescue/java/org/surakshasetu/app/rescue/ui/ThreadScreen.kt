package org.surakshasetu.app.rescue.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.outlined.Send
import androidx.compose.material.icons.outlined.Forum
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.surakshasetu.app.rescue.data.Msg
import org.surakshasetu.app.rescue.data.TeamLogic
import org.surakshasetu.app.rescue.data.TeamOutbox
import org.surakshasetu.app.ui.theme.AppCard
import org.surakshasetu.app.ui.theme.EmptyState
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.wire.Wire

/** One line in a thread: a server message, or one of ours that has not shown up in the synced thread yet. */
private data class Line(val key: String, val mine: Boolean, val from: String, val name: String, val text: String,
                        val atMs: Long, val state: String, val color: Color?, val item: TeamOutbox.Item?)

/**
 * A thread: [taskId] > 0 = the task's thread (team, command center and the people in the task);
 * 0 = the team channel (team and command center only). Our messages show their delivery state.
 */
@Composable
fun ThreadScreen(vm: RescueViewModel, taskId: Long, onBack: (() -> Unit)?) {
    val state by vm.state.collectAsStateWithLifecycle()
    val items by vm.items.collectAsStateWithLifecycle()
    val link by vm.link.collectAsStateWithLifecycle()
    val task = state.tasks.firstOrNull { it.id == taskId }
    val server: List<Msg> = if (taskId == 0L) state.channel else task?.messages ?: emptyList()
    var text by rememberSaveable(taskId) { mutableStateOf("") }

    // Ours, not (yet) in the synced thread: pending ones always; delivered ones until the synced copy arrives.
    val teamTexts = server.filter { it.from == "team" }.map { it.text }.toMutableList()
    val mine = items.filter { it.kind == TeamOutbox.KIND_MSG && it.task == taskId && it.state != TeamOutbox.RESENT }.filter { i ->
        if (i.state == TeamOutbox.DELIVERED) { val k = teamTexts.indexOf(i.text); if (k >= 0) { teamTexts.removeAt(k); false } else true } else true
    }
    val lines = server.map { m ->
        Line("s${m.id}${m.via}", m.from == "team", m.from, m.name, m.text, m.atMs, if (m.via == "sms") "by SMS" else "", null, null)
    } + mine.map { i ->
        Line("i${i.id}", true, "team", vm.repo.prefs.memberName, i.text, 0L, itemState(i), null, i)
    }

    Column(Modifier.fillMaxSize().background(P.bg)) {
        if (onBack != null) {
            Row(Modifier.fillMaxWidth().background(P.surface).padding(horizontal = 4.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onBack, modifier = Modifier.size(56.dp)) { Icon(Icons.AutoMirrored.Outlined.ArrowBack, "Back", tint = P.ink, modifier = Modifier.size(28.dp)) }
                Column(Modifier.weight(1f)) {
                    Text(if (taskId == 0L) "Team channel" else task?.label ?: "Task $taskId", style = MaterialTheme.typography.titleLarge, color = P.ink, maxLines = 1)
                    Text(if (taskId == 0L) "Your team and the command center" else "Your team, the command center and the people in this task",
                        color = P.muted, fontSize = 13.sp)
                }
            }
            LinkStrip(link)
        }
        val list = rememberLazyListState()
        LaunchedEffect(lines.size) { if (lines.isNotEmpty()) list.scrollToItem(lines.size - 1) }
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), state = list, contentPadding = PaddingValues(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (lines.isEmpty()) item {
                EmptyState(Icons.Outlined.Forum, "No messages yet", if (taskId == 0L) "Write to the command center: \"need water for 20\", \"boat damaged\" ..."
                    else "Messages here reach the command center and the people in this task (by SMS when they have no data).")
            }
            items(lines, key = { it.key }) { l -> Bubble(l, onResend = l.item?.takeIf { it.state == TeamOutbox.UNCONFIRMED || it.state == TeamOutbox.FAILED }
                ?.let { { vm.resend(it.id) } }) }
        }
        // Quick texts: one tap, no typing with wet gloves.
        val quick = if (taskId == 0L) listOf("Need backup", "Boat / vehicle damaged", "Need water and food", "Returning to base", "Fuel low")
            else listOf("We are on our way", "We are at your location", "Stay where you are", "Call out or wave a light", "Move to the roof / upper floor")
        LazyRow(contentPadding = PaddingValues(horizontal = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(quick) { q ->
                Box(Modifier.clip(RoundedCornerShape(50)).background(P.surface).clickable { vm.send(taskId, q) }
                    .padding(horizontal = 14.dp, vertical = 12.dp)) { Text(q, color = P.blue, fontWeight = FontWeight.SemiBold, fontSize = 15.sp) }
            }
        }
        val bytes = text.trim().toByteArray(Charsets.UTF_8).size
        Row(Modifier.fillMaxWidth().background(P.surface).padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(text, { text = it }, placeholder = { Text("Message") }, modifier = Modifier.weight(1f),
                supportingText = { Text("$bytes / ${Wire.MAX_MSG} bytes${if (bytes > Wire.MAX_MSG) " (will be cut)" else ""}",
                    color = if (bytes > Wire.MAX_MSG) P.red else P.muted) }, maxLines = 3, textStyle = MaterialTheme.typography.bodyLarge)
            Spacer(Modifier.width(8.dp))
            Box(Modifier.size(64.dp).clip(RoundedCornerShape(16.dp)).background(if (text.isBlank()) P.surface2 else P.blue)
                .clickable(enabled = text.isNotBlank()) { vm.send(taskId, text); text = "" }, contentAlignment = Alignment.Center) {
                Icon(Icons.AutoMirrored.Outlined.Send, "Send", tint = if (text.isBlank()) P.faint else Color.White, modifier = Modifier.size(28.dp))
            }
        }
    }
}

@Composable
private fun Bubble(l: Line, onResend: (() -> Unit)?) {
    val (bg, role) = when {
        l.mine -> P.blueSoft to "Team"
        l.from == "cc" -> P.violet.copy(alpha = 0.12f) to "Command center"
        l.from == "citizen" -> P.amberSoft to "Person"
        else -> P.surface2 to "System"
    }
    Row(Modifier.fillMaxWidth(), horizontalArrangement = if (l.mine) Arrangement.End else Arrangement.Start) {
        Column(Modifier.widthIn(max = 320.dp).clip(RoundedCornerShape(14.dp)).background(bg).padding(12.dp)) {
            Text(listOf(l.name.ifBlank { role }, if (l.name.isNotBlank() && !l.mine && l.name != role) role else null).filterNotNull().joinToString(" · "),
                color = when { l.mine -> P.blue; l.from == "cc" -> P.violet; l.from == "citizen" -> P.amber; else -> P.muted }, fontWeight = FontWeight.Bold, fontSize = 13.sp,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(l.text, color = P.ink, fontSize = 17.sp)
            val meta = listOf(if (l.item == null) clockTime(l.atMs) else "", l.state).filter { it.isNotBlank() }.joinToString(" · ")
            if (meta.isNotBlank()) Text(meta, color = l.item?.let { itemColor(it) } ?: P.muted, fontSize = 12.sp)
            if (onResend != null) Text("Send again", color = P.blue, fontWeight = FontWeight.Bold, fontSize = 15.sp,
                modifier = Modifier.clickable(onClick = onResend).padding(top = 6.dp))
        }
    }
}

/** Messages tab: the team channel first, then the threads of the team's tasks. */
@Composable
fun MessagesScreen(vm: RescueViewModel, onThread: (Long) -> Unit) {
    val state by vm.state.collectAsStateWithLifecycle()
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            val last = state.channel.lastOrNull()
            AppCard(onClick = { onThread(0) }) {
                Text("Team channel", style = MaterialTheme.typography.titleLarge, color = P.ink)
                Text(last?.let { "${it.name.ifBlank { TeamLogic.fromLabel(it.from) }}: ${it.text}" } ?: "Your team and the command center",
                    color = P.muted, maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
        }
        val threads = state.tasks.sortedWith(compareByDescending<org.surakshasetu.app.rescue.data.TeamTask> { it.active }
            .thenByDescending { it.messages.lastOrNull()?.atMs ?: 0 })
        if (threads.isNotEmpty()) item { SectionTitle("Task threads") }
        items(threads, key = { it.id }) { t ->
            val last = t.messages.lastOrNull()
            AppCard(onClick = { onThread(t.id) }) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(t.label, style = MaterialTheme.typography.titleMedium, color = P.ink, modifier = Modifier.weight(1f), maxLines = 1)
                    StatusChip(t.status, TeamLogic.statusLabel(t.status))
                }
                Text(last?.let { "${it.name.ifBlank { TeamLogic.fromLabel(it.from) }}: ${it.text}" } ?: "No messages yet", color = P.muted,
                    maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}
