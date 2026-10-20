package org.surakshasetu.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Send
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Forum
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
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
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.delay
import org.surakshasetu.app.data.Reasons
import org.surakshasetu.app.data.Replies
import org.surakshasetu.app.data.Rescue
import org.surakshasetu.app.data.RescueMsg
import org.surakshasetu.app.data.Repo
import org.surakshasetu.app.ui.theme.Eyebrow
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.Pill
import org.surakshasetu.app.ui.theme.km

/** How long after NEED HELP the person may cancel it (the server's rescue.CANCEL_WINDOW). */
const val CANCEL_WINDOW_MS = 2 * 60_000L

/**
 * "Your rescue" in emergency mode: where the help request is (received, team assigned, on the way,
 * here, searching), the team's question with big Yes / No answers (No asks why), the thread with the
 * team and the command center, and "cancel" for a request sent by mistake (first 2 min).
 * [rescue] null + [helpActive] = sent, the server has not made a task yet.
 */
@Composable
fun RescueCard(
    rescueIn: Rescue?, helpActive: Boolean, helpSentAt: Long, supersededId: Long, receiptAt: Long,
    onReply: (kind: Int, reason: Int, people: Int, note: String) -> Unit,
    onOpenThread: () -> Unit,
) {
    // A new help request after an earlier rescue finished: show the new request, not the old result.
    val rescue = rescueIn?.takeUnless { helpActive && (it.status in Repo.FINAL_SHOWN || it.id == supersededId) }
    if (rescue == null && !helpActive) return
    var now by rememberSaveable { mutableLongStateOf(System.currentTimeMillis()) }
    val cancelLeft = CANCEL_WINDOW_MS - (now - helpSentAt)
    val canCancel = helpSentAt > 0 && cancelLeft > 0 && (rescue == null || rescue.status in setOf("open", "assigned"))
    LaunchedEffect(canCancel) { while (canCancel) { delay(1000); now = System.currentTimeMillis() } }
    var why by rememberSaveable { mutableStateOf<String?>(null) }          // "confirm" | "see_team": the No dialog
    var askCancel by rememberSaveable { mutableStateOf(false) }

    val st = rescue?.status ?: if (receiptAt >= helpSentAt && helpSentAt > 0) "open" else "sent"
    val final = st in Repo.FINAL_SHOWN
    val (tone, soft) = when (st) {
        "closed" -> P.green to P.greenSoft
        "dismissed", "cancelled" -> P.muted to P.surface2
        "on_scene", "searching", "awaiting_confirm" -> P.amber to P.amberSoft
        "open", "sent" -> P.red to P.redSoft
        else -> P.blue to P.blueSoft
    }
    val team = rescue?.team ?: "A rescue team"
    val away = rescue?.distanceM?.takeIf { it > 0 && st in setOf("assigned", "en_route") }?.let { " · ${km(it.toDouble())} away" } ?: ""
    val (title, sub) = when (st) {
        "sent" -> "Help request sent" to "Waiting for the command center to confirm. Stay where you are safe; keep your phone on."
        // A task the detector opened (inside a danger zone, phone silent) when this phone never asked for help
        "open" -> if (rescue?.sweep == true && !helpActive) "You are inside a flood danger zone" to
            "Rescue teams will sweep this area. If you can reach your shelter safely, go now. Trapped or hurt? Press NEED HELP."
            else if (!helpActive) "A rescue team will check on you" to
            "You have been inside a danger zone for a long time. Tap I'M SAFE if you are fine, NEED HELP if you are trapped or hurt."
            else "Help request received" to "A rescue team is being assigned. Stay where you are safe; keep your phone on."
        "assigned" -> "$team is assigned to you" to "${rescue?.teamKind?.let { kindText(it) + " team" } ?: "Rescue team"}$away. They can see your location."
        "en_route" -> "$team is on the way" to "${rescue?.teamKind?.let { kindText(it) + " team" } ?: "Rescue team"}$away. Stay where you are."
        "on_scene" -> "$team has reached your location" to "Make yourself seen and heard: wave, shout, use a light."
        "searching" -> "$team is searching for you" to "They cannot see you. Shout, wave a cloth or a light. Tell them where you are below."
        "awaiting_confirm" -> "$team says you are rescued" to "Please confirm, so they can help the next person."
        "closed" -> "You are rescued" to "Stay with the team or go to your shelter. Stay safe."
        "dismissed" -> "Help request closed" to "The team found no one at your location. If you still need help, press NEED HELP again."
        "cancelled" -> "Help request cancelled" to "If you need help again, press NEED HELP."
        else -> st to ""
    }

    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(soft).border(1.dp, tone.copy(alpha = 0.5f), RoundedCornerShape(16.dp))
        .padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(if (st == "closed") Icons.Outlined.CheckCircle else Icons.Outlined.Groups, null, tint = tone, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(6.dp))
            Eyebrow("${if (helpActive) "Your rescue" else if (rescue?.sweep == true) "Area sweep" else "Rescue check"}${rescue?.let { " · #${it.id}" } ?: ""}", color = tone, modifier = Modifier.weight(1f))
            if (rescue?.fromSms == true) Pill("by SMS", P.amber, P.amberSoft)
        }
        Text(title, style = MaterialTheme.typography.titleLarge, color = P.ink, fontWeight = FontWeight.Bold)
        if (sub.isNotBlank()) Text(sub, style = MaterialTheme.typography.bodyMedium, color = P.ink2)
        if (!final) Progress(st)

        // The team's question: big answers, No asks why.
        rescue?.question?.let { q ->
            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(P.surface).border(2.dp, P.amber, RoundedCornerShape(14.dp))
                .padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(if (q == "confirm") "Have you been rescued?" else "Can you see the rescue team?",
                    style = MaterialTheme.typography.titleMedium, color = P.ink, fontWeight = FontWeight.Bold)
                rescue.questionDeadlineMs?.takeIf { q == "see_team" }?.let {
                    Text("Answer so the team knows you are here.", style = MaterialTheme.typography.bodySmall, color = P.muted)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Button(onClick = { onReply(if (q == "confirm") Replies.RESCUED_YES else Replies.SEE_TEAM_YES, 0, 0, "") },
                        modifier = Modifier.weight(1f).height(56.dp), shape = RoundedCornerShape(14.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = P.green, contentColor = Color.White)) {
                        Text("YES", fontWeight = FontWeight.ExtraBold, fontSize = 18.sp)
                    }
                    Button(onClick = { why = q }, modifier = Modifier.weight(1f).height(56.dp), shape = RoundedCornerShape(14.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = P.red, contentColor = Color.White)) {
                        Text("NO", fontWeight = FontWeight.ExtraBold, fontSize = 18.sp)
                    }
                }
            }
        }

        // The thread: last message + open.
        if (rescue != null && !final) {
            rescue.messages.lastOrNull()?.let { m ->
                Text("${senderLabel(m)}: ${m.text}", style = MaterialTheme.typography.bodySmall, color = P.ink2, maxLines = 2)
            }
            Button(onClick = onOpenThread, shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(containerColor = P.surface, contentColor = P.ink)) {
                Icon(Icons.Outlined.Forum, null, Modifier.size(16.dp))
                Text(if (rescue.messages.isEmpty()) "  Message the team" else "  Messages (${rescue.messages.size})")
            }
        } else if (rescue != null && rescue.messages.isNotEmpty()) {
            TextButton(onClick = onOpenThread) { Text("Messages (${rescue.messages.size})", color = P.ink2) }
        }

        if (canCancel) TextButton(onClick = { askCancel = true }) {
            Icon(Icons.Outlined.Schedule, null, Modifier.size(15.dp), tint = P.muted)
            Text("  Sent by mistake? Cancel help (${cancelLeft / 60_000}:${"%02d".format((cancelLeft / 1000) % 60)})", color = P.muted)
        }
    }

    why?.let { q ->
        ReasonDialog(q, onDismiss = { why = null }) { reason, people, note ->
            why = null
            onReply(if (q == "confirm") Replies.RESCUED_NO else Replies.SEE_TEAM_NO, reason, people, note)
        }
    }
    if (askCancel) AlertDialog(
        onDismissRequest = { askCancel = false },
        containerColor = P.surface,
        title = { Text("Cancel your help request?", color = P.ink) },
        text = { Text("Only if you pressed NEED HELP by mistake and are safe. The team will be told.", color = P.ink2) },
        confirmButton = {
            Button(onClick = { askCancel = false; onReply(Replies.CANCEL, 0, 0, "") },
                colors = ButtonDefaults.buttonColors(containerColor = P.red)) { Text("Yes, cancel help") }
        },
        dismissButton = { TextButton(onClick = { askCancel = false }) { Text("No, keep it") } },
    )
}

private fun kindText(k: String) = when (k) {
    "boat" -> "Boat"; "foot" -> "On-foot"; "vehicle", "car" -> "Vehicle"; "medical" -> "Medical"; "helicopter" -> "Air"
    else -> k.replaceFirstChar(Char::uppercase)
}

/** Received -> team assigned -> on the way -> here, as four segments. */
@Composable
private fun Progress(st: String) {
    val step = when (st) { "sent" -> 0; "open" -> 1; "assigned" -> 2; "en_route" -> 3; else -> 4 }
    val labels = listOf("Received", "Team", "On the way", "Here")
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
        labels.forEachIndexed { i, l ->
            Column(Modifier.weight(1f)) {
                Box(Modifier.fillMaxWidth().height(5.dp).clip(RoundedCornerShape(3.dp)).background(if (i < step) P.blue else P.line))
                Text(l, fontSize = 11.sp, color = if (i < step) P.ink2 else P.muted, modifier = Modifier.padding(top = 2.dp))
            }
        }
    }
}

private fun senderLabel(m: RescueMsg) = if (m.name == "System") "Update" else when (m.from) {
    "me" -> "You"; "system" -> "Update"; "cc" -> m.name.ifBlank { "Command center" }; else -> m.name.ifBlank { "Rescue team" }
}

/** Why "No": one reason, how many people are still there, a few words for "Something else". */
@Composable
private fun ReasonDialog(question: String, onDismiss: () -> Unit, onSend: (Int, Int, String) -> Unit) {
    var reason by rememberSaveable { mutableIntStateOf(0) }
    var people by rememberSaveable { mutableIntStateOf(1) }
    var note by rememberSaveable { mutableStateOf("") }
    val options = if (question == "confirm") Reasons.NOT_RESCUED else Reasons.CANT_SEE
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = P.surface,
        title = { Text(if (question == "confirm") "What is wrong?" else "Why can't you see them?", color = P.ink) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                options.forEach { (code, label) ->
                    val on = reason == code
                    Text(label, style = MaterialTheme.typography.titleSmall, color = P.ink,
                        modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(if (on) P.redSoft else P.surface2)
                            .border(if (on) 2.dp else 1.dp, if (on) P.red else P.line, RoundedCornerShape(12.dp))
                            .clickable { reason = code }.padding(12.dp))
                }
                Text("How many people are still there?", color = P.ink2)
                Stepper(people) { people = it }
                if (reason == Reasons.OTHER) OutlinedTextField(note, { note = it.take(80) }, Modifier.fillMaxWidth(),
                    label = { Text("A few words") }, placeholder = { Text("e.g. we are behind the temple") })
                Text("The team keeps your rescue open and sees this at once.", style = MaterialTheme.typography.bodySmall, color = P.muted)
            }
        },
        confirmButton = {
            Button(onClick = { onSend(reason, people, note) }, enabled = reason != 0,
                colors = ButtonDefaults.buttonColors(containerColor = P.red)) { Text("Send") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Back") } },
    )
}

private val QUICK = listOf("I am here", "We can hear you", "Water is rising", "Need medical help", "Please hurry", "We moved to a roof")

/** The rescue's thread with the team and the command center. Works by SMS too (one message per text). */
@Composable
fun RescueThread(rescue: Rescue, onSend: (String) -> Unit, onClose: () -> Unit) {
    var text by rememberSaveable { mutableStateOf("") }
    val list = rememberLazyListState()
    LaunchedEffect(rescue.messages.size) { if (rescue.messages.isNotEmpty()) list.animateScrollToItem(rescue.messages.size - 1) }
    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        Column(Modifier.fillMaxSize().background(P.bg).systemBarsPadding().imePadding()) {
            Row(Modifier.fillMaxWidth().background(P.surface).padding(horizontal = 8.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onClose) { Icon(Icons.Outlined.Close, "Close", tint = P.ink) }
                Column(Modifier.weight(1f)) {
                    Text("Messages · rescue #${rescue.id}", style = MaterialTheme.typography.titleMedium, color = P.ink)
                    Text("${rescue.team ?: "Command center"} and the command center read this", style = MaterialTheme.typography.bodySmall, color = P.muted)
                }
            }
            LazyColumn(Modifier.weight(1f).fillMaxWidth().padding(horizontal = 12.dp), state = list,
                verticalArrangement = Arrangement.spacedBy(8.dp)) {
                item { Spacer(Modifier.height(8.dp)) }
                if (rescue.messages.isEmpty()) item {
                    Text("No messages yet. Tell the team where exactly you are, how many people, anything they should know.",
                        style = MaterialTheme.typography.bodyMedium, color = P.muted, modifier = Modifier.padding(vertical = 24.dp))
                }
                items(rescue.messages, key = { "${it.id}-${it.atMs}-${it.text.hashCode()}" }) { m -> Bubble(m) }
                item { Spacer(Modifier.height(8.dp)) }
            }
            Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 12.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                QUICK.forEach { q ->
                    Text(q, color = P.ink, style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.clip(RoundedCornerShape(50)).background(P.surface2).border(1.dp, P.line, RoundedCornerShape(50))
                            .clickable { onSend(q) }.padding(horizontal = 12.dp, vertical = 8.dp))
                }
            }
            Row(Modifier.fillMaxWidth().background(P.surface).padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(text, { text = it.take(Repo.MSG_MAX) }, Modifier.weight(1f), placeholder = { Text("Message") },
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send, capitalization = KeyboardCapitalization.Sentences),
                    keyboardActions = KeyboardActions(onSend = { if (text.isNotBlank()) { onSend(text); text = "" } }),
                    supportingText = { Text("${text.length}/${Repo.MSG_MAX} · goes by SMS if there is no internet", fontSize = 11.sp) })
                IconButton(onClick = { if (text.isNotBlank()) { onSend(text); text = "" } }, enabled = text.isNotBlank()) {
                    Icon(Icons.AutoMirrored.Outlined.Send, "Send", tint = if (text.isNotBlank()) P.blue else P.muted)
                }
            }
        }
    }
}

@Composable
private fun Bubble(m: RescueMsg) {
    val mine = m.from == "me"
    if (m.from == "system" || m.name == "System") {
        Text(m.text, style = MaterialTheme.typography.bodySmall, color = P.muted, fontStyle = FontStyle.Italic,
            modifier = Modifier.fillMaxWidth().padding(horizontal = 24.dp))
        return
    }
    Box(Modifier.fillMaxWidth(), contentAlignment = if (mine) Alignment.CenterEnd else Alignment.CenterStart) {
        Column(Modifier.widthIn(max = 300.dp).clip(RoundedCornerShape(14.dp))
            .background(if (mine) P.blueSoft else if (m.from == "team") P.violet.copy(alpha = 0.16f) else P.surface2)
            .padding(horizontal = 12.dp, vertical = 8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(senderLabel(m), fontSize = 11.sp, fontWeight = FontWeight.Bold, color = if (mine) P.blue else if (m.from == "team") P.violet else P.ink2)
            }
            Text(m.text, style = MaterialTheme.typography.bodyMedium, color = P.ink)
            Text(if (m.pending) "sending…" else clock(m.atMs), fontSize = 10.sp, color = P.muted)
        }
    }
}

private fun clock(ms: Long): String = if (ms <= 0) "" else
    java.time.Instant.ofEpochMilli(ms).atZone(java.time.ZoneId.of("Asia/Kolkata")).toLocalTime().withNano(0).toString().take(5)
