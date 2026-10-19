package org.surakshasetu.app.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.PowerManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CallMade
import androidx.compose.material.icons.outlined.CallReceived
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.Sms
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import org.surakshasetu.app.gateway.GatewayMode
import org.surakshasetu.app.gateway.GatewayService
import org.surakshasetu.app.ui.theme.AppCard
import org.surakshasetu.app.ui.theme.Eyebrow
import org.surakshasetu.app.ui.theme.ListRow
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.PrimaryButton
import org.surakshasetu.app.ui.theme.SecondaryButton
import org.surakshasetu.app.ui.theme.StatTile
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * The SMS gateway phone's only screen: is it relaying, is the server reachable, counts, the last
 * 30 messages (numbers masked), connection settings and permissions. No citizen registration needed.
 */
@Composable
fun GatewayScreen(vm: MainViewModel) {
    val ctx = LocalContext.current
    val p = vm.repo.prefs
    val s by GatewayMode.status.collectAsStateWithLifecycle()
    var server by rememberSaveable { mutableStateOf(p.serverUrl) }
    var secret by rememberSaveable { mutableStateOf(p.gatewaySecret) }
    var tick by remember { mutableIntStateOf(0) }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { tick++; GatewayService.start(ctx) }
    fun has(x: String) = ContextCompat.checkSelfPermission(ctx, x) == PackageManager.PERMISSION_GRANTED
    val smsOk = has(Manifest.permission.SEND_SMS) && has(Manifest.permission.RECEIVE_SMS)
    LaunchedEffect(Unit) { if (smsOk) GatewayService.start(ctx) }
    LaunchedEffect(Unit) { while (true) { delay(5_000); tick++ } }          // "polled n s ago" keeps moving
    val time = remember { SimpleDateFormat("HH:mm:ss", Locale.US) }

    Column(Modifier.fillMaxSize().background(P.bg).verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("SMS gateway", style = MaterialTheme.typography.headlineMedium, color = P.ink)
        Text("This phone relays citizens' SMS to the command center and its messages back. Keep it charging, with signal and SMS balance.",
            style = MaterialTheme.typography.bodyMedium, color = P.muted)
        check(tick >= 0)
        val polledAgo = if (s.lastPollMs > 0) (System.currentTimeMillis() - s.lastPollMs) / 1000 else -1
        val ok = s.running && s.serverOk == true && polledAgo in 0..30
        AppCard {
            ListRow(if (ok) Icons.Outlined.CheckCircle else Icons.Outlined.ErrorOutline, if (ok) P.green else P.amber,
                when { !smsOk -> "SMS permission needed"; !s.running -> "Stopped"; ok -> "Relaying"; else -> "Waiting for the server" },
                s.lastError ?: if (polledAgo >= 0) "Server checked ${polledAgo} s ago" else "Not connected yet") {}
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                StatTile("${s.inCount}", "", "received", Modifier.weight(1f))
                StatTile("${s.outCount}", "", "sent", Modifier.weight(1f))
                StatTile("${s.failCount}", "", "failed", Modifier.weight(1f))
                StatTile("${s.pendingIn}", "", "to forward", Modifier.weight(1f))
            }
            Spacer(Modifier.height(4.dp))
            if (!smsOk) PrimaryButton("Allow SMS", { ask.launch(buildList {
                add(Manifest.permission.SEND_SMS); add(Manifest.permission.RECEIVE_SMS)
                if (Build.VERSION.SDK_INT >= 33) add(Manifest.permission.POST_NOTIFICATIONS)
            }.toTypedArray()) }, Modifier.fillMaxWidth())
            else if (s.running) SecondaryButton("Stop gateway", { GatewayService.stop(ctx) }, Modifier.fillMaxWidth())
            else PrimaryButton("Start gateway", { GatewayService.start(ctx) }, Modifier.fillMaxWidth())
        }
        AppCard {
            Eyebrow("Messages (newest first)")
            if (s.log.isEmpty()) Text("Nothing yet. Text SAFE to this phone from another phone to test.", color = P.muted,
                style = MaterialTheme.typography.bodySmall)
            s.log.forEach { e ->
                val (icon, color) = when (e.dir) {
                    "in" -> Icons.Outlined.CallReceived to P.blue
                    "err" -> Icons.Outlined.ErrorOutline to P.red
                    else -> Icons.Outlined.CallMade to P.green
                }
                ListRow(icon, color, "${time.format(Date(e.atMs))} · ${if (e.dir == "in") "from" else "to"} ${e.who}", e.text) {}
            }
        }
        AppCard {
            Eyebrow("Connection")
            OutlinedTextField(server, { server = it }, Modifier.fillMaxWidth(), label = { Text("Command center address") }, singleLine = true,
                shape = RoundedCornerShape(12.dp))
            OutlinedTextField(secret, { secret = it }, Modifier.fillMaxWidth(), label = { Text("Gateway secret (SMS_GATEWAY_SECRET)") }, singleLine = true,
                shape = RoundedCornerShape(12.dp))
            PrimaryButton("Save", { p.serverUrl = server; p.gatewaySecret = secret; GatewayMode.wake.tryEmit(Unit) }, Modifier.fillMaxWidth())
            val batteryOk = ctx.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(ctx.packageName)
            ListRow(if (batteryOk) Icons.Outlined.CheckCircle else Icons.Outlined.ErrorOutline, if (batteryOk) P.green else P.amber,
                "Battery saver exemption", if (batteryOk) "Allowed" else "Needed so the phone never pauses the gateway") {
                if (!batteryOk) TextButton(onClick = { requestBatteryExemption(ctx) }) { Text("Allow") }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Not the gateway?", color = P.muted, style = MaterialTheme.typography.bodySmall)
            TextButton(onClick = { GatewayService.stop(ctx); vm.setRole("citizen") }) { Text("Use as a citizen's phone") }
        }
        Spacer(Modifier.height(24.dp))
    }
}
