package org.surakshasetu.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Campaign
import androidx.compose.material.icons.outlined.DirectionsRun
import androidx.compose.material.icons.outlined.ExitToApp
import androidx.compose.material.icons.outlined.House
import androidx.compose.material.icons.outlined.VolunteerActivism
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import org.surakshasetu.app.data.AtShelter
import org.surakshasetu.app.data.Broadcast
import org.surakshasetu.app.data.Evac
import org.surakshasetu.app.data.RoleRequest
import org.surakshasetu.app.ui.theme.Eyebrow
import org.surakshasetu.app.ui.theme.P

private fun hhmm(ms: Long): String =
    java.time.Instant.ofEpochMilli(ms).atZone(java.time.ZoneId.of("Asia/Kolkata")).toLocalTime().withNano(0).toString().take(5)

/**
 * An evacuation order for this household: EVACUATE (red, leave now / by a time) or WARNING (amber,
 * prepare to leave). The leave-by time counts down on the server's clock.
 */
@Composable
fun EvacBanner(e: Evac, serverNow: () -> Long, onRoute: (() -> Unit)? = null) {
    var now by remember { mutableLongStateOf(serverNow()) }
    LaunchedEffect(e.id) { while (true) { now = serverNow(); delay(15_000) } }
    val left = e.leaveByMs - now
    val color = if (e.evacuate) P.red else P.amber
    val fg = if (e.evacuate) Color.White else Color.Black
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(color).padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.DirectionsRun, null, tint = fg, modifier = Modifier.size(22.dp))
            Spacer(Modifier.width(8.dp))
            Text(if (e.evacuate) "EVACUATE" else "PREPARE TO LEAVE", color = fg, fontWeight = FontWeight.ExtraBold, fontSize = 18.sp,
                modifier = Modifier.weight(1f))
            Text(e.zone, color = fg, style = MaterialTheme.typography.bodySmall, maxLines = 1)
        }
        Text(
            when {
                left <= 2 * 60_000 -> "Leave NOW"
                left < 60 * 60_000 -> "Leave by ${hhmm(e.leaveByMs)} (in ${left / 60_000} min)"
                else -> "Leave by ${hhmm(e.leaveByMs)} (in ${left / 3_600_000} h ${(left / 60_000) % 60} min)"
            },
            color = fg, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.titleLarge,
        )
        Text(e.message, color = fg, style = MaterialTheme.typography.bodyMedium)
        if (e.vulnerable) Text("You are told early because someone in your family needs more time to move.", color = fg,
            style = MaterialTheme.typography.bodySmall)
        onRoute?.let {
            Button(onClick = it, shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(containerColor = fg, contentColor = color)) { Text("Show my route") }
        }
    }
}

/** The newest broadcast from the command center (until the person closes it). Reports "seen" once shown. */
@Composable
fun BroadcastBanner(list: List<Broadcast>, dismissedId: Long, onSeen: (Long) -> Unit, onDismiss: (Long) -> Unit) {
    val b = list.firstOrNull { it.id > dismissedId } ?: return
    LaunchedEffect(b.id) { onSeen(b.id) }
    val (bg, fg) = when (b.level) { "urgent" -> P.red to Color.White; "warning" -> P.amber to Color.Black; else -> P.blue to Color.White }
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(bg).padding(12.dp), verticalAlignment = Alignment.Top) {
        Icon(Icons.Outlined.Campaign, null, tint = fg, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(8.dp))
        Column(Modifier.weight(1f)) {
            Text("Command center · ${hhmm(b.atMs)}", color = fg, fontSize = 11.sp, fontWeight = FontWeight.Bold)
            Text(b.text, color = fg, style = MaterialTheme.typography.bodyMedium)
        }
        TextButton(onClick = { onDismiss(b.id) }) { Text("OK", color = fg, fontWeight = FontWeight.Bold) }
    }
}

/**
 * Checked in at a shelter: jobs the desk asks for (yes / no), my job and shift, the requests box,
 * and "I'm leaving the shelter" (so the shelter's numbers stay true).
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun AtShelterCard(at: AtShelter, roles: List<RoleRequest>, onAnswer: (Long, Boolean) -> Unit, onRequest: (String, String) -> Unit,
                  onLeave: () -> Unit) {
    var ask by rememberSaveable { mutableStateOf(false) }
    var leave by rememberSaveable { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(P.greenSoft).border(1.dp, P.green.copy(alpha = 0.5f), RoundedCornerShape(16.dp))
        .padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.House, null, tint = P.green, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(6.dp))
            Eyebrow("You are at the shelter", color = P.green)
        }
        Text(at.name, style = MaterialTheme.typography.titleLarge, color = P.ink, fontWeight = FontWeight.Bold)
        roles.forEach { r ->
            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(P.surface).padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Outlined.VolunteerActivism, null, tint = P.blue, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text(if (r.asked) "The shelter needs your help" else "Your job", style = MaterialTheme.typography.titleSmall, color = P.ink)
                }
                Text(r.label + (if (r.startMs != null && r.endMs != null) " · ${hhmm(r.startMs)}-${hhmm(r.endMs)}" else ""),
                    style = MaterialTheme.typography.bodyLarge, color = P.ink, fontWeight = FontWeight.SemiBold)
                if (r.asked) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { onAnswer(r.id, true) }, colors = ButtonDefaults.buttonColors(containerColor = P.green)) { Text("Yes, I can help") }
                    TextButton(onClick = { onAnswer(r.id, false) }) { Text("Not now", color = P.muted) }
                } else Text("Thank you. Go to the desk at the start of your shift.", style = MaterialTheme.typography.bodySmall, color = P.muted)
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { ask = true }, shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(containerColor = P.surface, contentColor = P.ink)) { Text("I need something") }
            TextButton(onClick = { leave = true }) {
                Icon(Icons.Outlined.ExitToApp, null, Modifier.size(16.dp), tint = P.muted); Text(" I'm leaving", color = P.muted)
            }
        }
    }
    if (ask) RequestDialog(onDismiss = { ask = false }) { k, t -> ask = false; onRequest(k, t) }
    if (leave) AlertDialog(
        onDismissRequest = { leave = false }, containerColor = P.surface,
        title = { Text("Leaving the shelter?", color = P.ink) },
        text = { Text("The shelter keeps an accurate count of who is inside. If you go out, your location is shared again until you are safe.", color = P.ink2) },
        confirmButton = { Button(onClick = { leave = false; onLeave() }) { Text("Yes, I'm leaving") } },
        dismissButton = { TextButton(onClick = { leave = false }) { Text("Stay") } },
    )
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RequestDialog(onDismiss: () -> Unit, onSend: (String, String) -> Unit) {
    var kind by rememberSaveable { mutableStateOf("supplies") }
    var text by rememberSaveable { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss, containerColor = P.surface,
        title = { Text("What do you need?", color = P.ink) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("supplies" to "Food / water / items", "medical" to "Medicine / doctor", "sanitation" to "Toilets / cleaning", "other" to "Other")
                        .forEach { (k, l) -> FilterChip(kind == k, { kind = k }, { Text(l) }) }
                }
                OutlinedTextField(text, { text = it.take(200) }, Modifier.fillMaxWidth(), label = { Text("Details") },
                    placeholder = { Text("e.g. baby food, insulin for my mother") })
                Text("Goes to the shelter desk.", style = MaterialTheme.typography.bodySmall, color = P.muted)
            }
        },
        confirmButton = { Button(onClick = { onSend(kind, text) }, enabled = text.isNotBlank()) { Text("Send") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

/** Skills chips + "willing to volunteer" (onboarding and Settings). */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SkillsPicker(selected: Set<String>, volunteer: Boolean, onToggle: (String) -> Unit, onVolunteer: (Boolean) -> Unit) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        org.surakshasetu.app.data.Skills.ALL.forEach { (k, l) -> FilterChip(k in selected, { onToggle(k) }, { Text(l) }) }
    }
    Row(Modifier.fillMaxWidth().clickable { onVolunteer(!volunteer) }.padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        androidx.compose.material3.Switch(volunteer, onVolunteer)
        Spacer(Modifier.width(10.dp))
        Text("I'm willing to volunteer at a shelter (food, registration, cleaning ...)", style = MaterialTheme.typography.bodyMedium, color = P.ink)
    }
    Spacer(Modifier.height(2.dp))
    Text("Optional. Only the manager of the shelter you are in sees this; you can always say no.",
        style = MaterialTheme.typography.bodySmall, color = P.muted)
}
