package org.surakshasetu.app.rescue.ui

import android.annotation.SuppressLint
import android.content.Intent
import android.net.Uri
import android.os.PowerManager
import android.provider.Settings
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Logout
import androidx.compose.material.icons.outlined.BatteryAlert
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.PauseCircle
import androidx.compose.material.icons.outlined.SupportAgent
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import org.surakshasetu.app.rescue.data.TeamLogic
import org.surakshasetu.app.rescue.data.TeamLogic.A_AVAILABLE
import org.surakshasetu.app.rescue.data.TeamLogic.A_BACKUP
import org.surakshasetu.app.rescue.data.TeamLogic.A_OFF_DUTY
import org.surakshasetu.app.rescue.data.TeamLogic.A_TEAM_SOS
import org.surakshasetu.app.rescue.data.TeamOutbox
import org.surakshasetu.app.ui.theme.AppCard
import org.surakshasetu.app.ui.theme.HoldButton
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.Pill
import org.surakshasetu.app.ui.theme.DemoPlaceCard

/** Team tab: duty status, backup, TEAM SOS, what was sent and how, settings, sign out. */
@Composable
fun TeamScreen(vm: RescueViewModel) {
    val state by vm.state.collectAsStateWithLifecycle()
    val items by vm.items.collectAsStateWithLifecycle()
    val link by vm.link.collectAsStateWithLifecycle()
    val ctx = LocalContext.current
    val p = vm.repo.prefs
    val team = state.team
    // A status change waiting to reach the server shows at once.
    val pendingDuty = items.lastOrNull { it.kind == TeamOutbox.KIND_ACTION && it.task == 0L && it.pending && it.action in setOf(A_AVAILABLE, A_OFF_DUTY) }
    val status = when (pendingDuty?.action) { A_AVAILABLE -> "available"; A_OFF_DUTY -> "off_duty"; else -> team?.status ?: "available" }
    var server by rememberSaveable { mutableStateOf(p.serverUrl) }
    var gateway by rememberSaveable { mutableStateOf(p.gatewayNumber) }
    var confirmOut by remember { mutableStateOf(false) }
    LaunchedEffect(confirmOut) { if (confirmOut) { delay(4000); confirmOut = false } }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)) {
        AppCard {
            Text(team?.name ?: "Your team", style = MaterialTheme.typography.headlineSmall, color = P.ink)
            Text(listOfNotNull(team?.kind?.replaceFirstChar(Char::uppercase), team?.capacity?.takeIf { it > 0 }?.let { "holds $it people" },
                "signed in as ${p.memberName}").joinToString(" · "), color = P.ink2)
            Gap(8)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Pill(dutyLabel(status), dutyColor(status))
                if (pendingDuty != null) { Spacer(Modifier.width(8.dp)); Text(itemState(pendingDuty), color = itemColor(pendingDuty), fontSize = 13.sp) }
            }
        }
        SectionTitle("Duty")
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            BigButton("AVAILABLE", P.green, icon = Icons.Outlined.CheckCircle, filled = status == "available",
                sub = "Ready for tasks; location every 5 min") { vm.act(A_AVAILABLE) }
            BigButton("OFF DUTY", P.muted, icon = Icons.Outlined.PauseCircle, filled = status == "off_duty",
                sub = "No new tasks; location sharing stops") { vm.act(A_OFF_DUTY) }
            BigButton("NEED BACKUP", P.amber, icon = Icons.Outlined.SupportAgent, filled = false,
                sub = "Alert the command center with your location") { vm.act(A_BACKUP) }
            HoldButton("HOLD FOR TEAM SOS", P.red, Modifier.fillMaxWidth()) { vm.act(A_TEAM_SOS) }
            Text("TEAM SOS = the team itself is in danger. Highest alert on the dashboard, with your location.", color = P.muted, fontSize = 13.sp)
        }

        SectionTitle("Sent from this phone")
        val recent = items.filter { it.state != TeamOutbox.RESENT }.takeLast(15).reversed()
        if (recent.isEmpty()) Text("Nothing yet.", color = P.muted)
        recent.forEach { i ->
            Row(Modifier.fillMaxWidth().padding(vertical = 5.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    val what = if (i.kind == TeamOutbox.KIND_MSG) "Message: ${i.text}" else TeamLogic.actionLabel(i.action) +
                        (if (i.task > 0) " · task ${i.task}" else "") + (if (i.count > 0) " · ${i.count} ${if (i.count == 1) "person" else "people"}" else "")
                    Text(what, color = P.ink, fontSize = 15.sp, maxLines = 1)
                    Text("${itemState(i)}${if (i.seq > 0) " · #${i.seq}" else ""} · ${phoneAgo(i.doneAt.takeIf { it > 0 } ?: i.createdAt)}",
                        color = itemColor(i), fontSize = 13.sp)
                }
                if (i.state == TeamOutbox.UNCONFIRMED || i.state == TeamOutbox.FAILED)
                    Text("Send again", color = P.blue, fontWeight = FontWeight.Bold, modifier = Modifier.clickable { vm.resend(i.id) }.padding(12.dp))
            }
        }
        Text("${link.queued} waiting · last sync ${if (link.lastSyncAt > 0) phoneAgo(link.lastSyncAt) else "never"}", color = P.muted, fontSize = 13.sp)

        SectionTitle("Connection")
        AppCard {
            OutlinedTextField(server, { server = it.trim() }, label = { Text("Command center address") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            Gap(6)
            OutlinedTextField(gateway, { gateway = it }, label = { Text("SMS gateway number(s)") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                supportingText = { Text("Used when there is no data. Two phones: \"num1, num2\"") })
            Gap(8)
            BigButton("SAVE", P.blue, filled = false) { vm.saveSettings(server, gateway) }
        }
        Gap(10)
        BatteryCard()
        Gap(10)
        DemoPlaceCard()
        Gap(16)
        val waiting = vm.repo.outbox.pendingItems().size
        BigButton(if (confirmOut) "TAP AGAIN TO SIGN OUT" else "SIGN OUT", P.red, icon = Icons.AutoMirrored.Outlined.Logout, filled = confirmOut,
            sub = if (waiting > 0) "$waiting unsent actions stay on this phone for the next sign-in" else null) {
            if (confirmOut) vm.signOut(dropQueue = false) else confirmOut = true
        }
        Gap(24)
    }
}

@SuppressLint("BatteryLife")
@Composable
private fun BatteryCard() {
    val ctx = LocalContext.current
    val pm = ctx.getSystemService(PowerManager::class.java)
    val exempt = pm?.isIgnoringBatteryOptimizations(ctx.packageName) == true
    if (exempt) return
    AppCard(tint = P.amberSoft) {
        Text("Battery saver may pause location sharing", color = P.amber, fontWeight = FontWeight.Bold)
        Text("Allow the app to run in the background so the command center keeps seeing the team with the screen off.", color = P.ink2)
        Gap(8)
        BigButton("ALLOW", P.amber, icon = Icons.Outlined.BatteryAlert, filled = false) {
            runCatching {
                ctx.startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${ctx.packageName}")))
            }
        }
    }
}

fun dutyLabel(s: String) = when (s) { "available" -> "Available"; "busy" -> "Busy"; "off_duty" -> "Off duty"; "backup" -> "Needs backup"; "sos" -> "TEAM SOS"; else -> s }

@Composable
fun dutyColor(s: String) = when (s) { "available" -> P.green; "busy" -> P.blue; "backup" -> P.amber; "sos" -> P.red; else -> P.muted }
