package org.surakshasetu.app.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.PowerManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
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
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import org.surakshasetu.app.BuildConfig
import org.surakshasetu.app.ui.theme.AppCard
import org.surakshasetu.app.ui.theme.Eyebrow
import org.surakshasetu.app.ui.theme.ListRow
import kotlinx.coroutines.launch
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.PrimaryButton
import org.surakshasetu.app.ui.theme.SecondaryButton
import org.surakshasetu.app.ui.theme.DemoPlaceCard

/** Settings: connection, SMS gateway number, permissions, this phone's role, your registration. */
@Composable
fun SettingsScreen(vm: MainViewModel, onBack: () -> Unit) {
    val ctx = LocalContext.current
    val p = vm.repo.prefs
    var server by rememberSaveable { mutableStateOf(p.serverUrl) }
    var gateway by rememberSaveable { mutableStateOf(p.gatewayNumber) }
    var role by rememberSaveable { mutableStateOf(p.role) }
    var tick by remember { mutableIntStateOf(0) }
    val owner = LocalLifecycleOwner.current
    DisposableEffect(owner) {
        val obs = LifecycleEventObserver { _, e -> if (e == Lifecycle.Event.ON_RESUME) tick++ }
        owner.lifecycle.addObserver(obs)
        onDispose { owner.lifecycle.removeObserver(obs) }
    }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { tick++ }
    fun has(x: String) = ContextCompat.checkSelfPermission(ctx, x) == PackageManager.PERMISSION_GRANTED

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        AppCard {
            Eyebrow("Connection")
            Spacer(Modifier.height(6.dp))
            OutlinedTextField(server, { server = it }, Modifier.fillMaxWidth(), label = { Text("Command center address") }, singleLine = true,
                shape = RoundedCornerShape(12.dp), supportingText = { Text("Laptop's LAN IP, port 8000 · emulator: http://10.0.2.2:8000") })
            OutlinedTextField(gateway, { gateway = it }, Modifier.fillMaxWidth(), label = { Text("SMS gateway number(s)") }, singleLine = true,
                shape = RoundedCornerShape(12.dp), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone),
                supportingText = { Text("With no internet, reports go here by SMS. Two gateways on different operators? Separate with a comma: the next one is used if a help text gets no receipt.") })
            PrimaryButton("Save", {
                p.serverUrl = server; p.gatewayNumber = gateway; p.role = role
                vm.settingsSaved(); vm.refreshAll(); onBack()
            }, Modifier.fillMaxWidth())
        }
        AppCard {
            Eyebrow("Permissions")
            check(tick >= 0)       // re-read after each answer / resume
            val rows = buildList {
                add(Triple("Location", has(Manifest.permission.ACCESS_FINE_LOCATION), arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)))
                if (Build.VERSION.SDK_INT >= 29) add(Triple("Location all the time (emergency only)", has(Manifest.permission.ACCESS_BACKGROUND_LOCATION), arrayOf(Manifest.permission.ACCESS_BACKGROUND_LOCATION)))
                if (Build.VERSION.SDK_INT >= 33) add(Triple("Notifications", has(Manifest.permission.POST_NOTIFICATIONS), arrayOf(Manifest.permission.POST_NOTIFICATIONS)))
                add(Triple("SMS", has(Manifest.permission.SEND_SMS) && has(Manifest.permission.RECEIVE_SMS), arrayOf(Manifest.permission.SEND_SMS, Manifest.permission.RECEIVE_SMS)))
                add(Triple("Phone calls", has(Manifest.permission.CALL_PHONE), arrayOf(Manifest.permission.CALL_PHONE)))
            }
            rows.forEach { (label, ok, perms) ->
                ListRow(if (ok) Icons.Outlined.CheckCircle else Icons.Outlined.ErrorOutline, if (ok) P.green else P.amber, label,
                    if (ok) "Allowed" else "Not allowed") { if (!ok) TextButton(onClick = { ask.launch(perms) }) { Text("Allow") } }
            }
            val batteryOk = ctx.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(ctx.packageName)
            ListRow(if (batteryOk) Icons.Outlined.CheckCircle else Icons.Outlined.ErrorOutline, if (batteryOk) P.green else P.amber,
                "Battery saver exemption", if (batteryOk) "Allowed" else "Needed to switch to emergency mode in the background") {
                if (!batteryOk) TextButton(onClick = { requestBatteryExemption(ctx) }) { Text("Allow") }
            }
        }
        AppCard {
            Eyebrow("This phone is")
            Row(verticalAlignment = Alignment.CenterVertically) { RadioButton(role == "citizen", { role = "citizen" }); Text("A citizen's phone") }
            Row(verticalAlignment = Alignment.CenterVertically) {
                RadioButton(role == "gateway", { role = "gateway"; vm.setRole("gateway") })
                Text("The command center's SMS gateway (switches at once)")
            }
        }
        SkillsCard(vm)
        PrivacyCard(vm)
        DemoPlaceCard { vm.updateHere(ctx) }
        AppCard {
            Eyebrow("Registered as")
            Text("${p.name} · ${p.phone} · citizen #${p.citizenId}", style = MaterialTheme.typography.bodyMedium, color = P.ink)
            Spacer(Modifier.height(8.dp))
            SecondaryButton("Register again (clears this phone's data)", {
                p.token = null; p.forgetRegistration(); vm.repo.queue.clear(); android.os.Process.killProcess(android.os.Process.myPid())
            }, Modifier.fillMaxWidth())
        }
        Text("Suraksha Setu ${BuildConfig.VERSION_NAME} · Wire v1 · maps © OpenStreetMap contributors, OpenFreeMap",
            style = MaterialTheme.typography.labelSmall, color = P.faint)
        Spacer(Modifier.height(24.dp))
    }
}


/** My skills and "willing to volunteer", saved on the command center. */
@Composable
private fun SkillsCard(vm: MainViewModel) {
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var loaded by remember { mutableStateOf<Pair<List<String>, Boolean>?>(null) }
    var skills by remember { mutableStateOf(setOf<String>()) }
    var volunteer by remember { mutableStateOf(false) }
    var saved by remember { mutableStateOf<String?>(null) }
    androidx.compose.runtime.LaunchedEffect(Unit) {
        vm.repo.mySkills()?.let { loaded = it; skills = it.first.toSet(); volunteer = it.second }
    }
    AppCard {
        Eyebrow("Skills you can offer")
        if (loaded == null) Text("Needs the network to load.", style = MaterialTheme.typography.bodySmall, color = P.muted)
        else {
            SkillsPicker(skills, volunteer, { k -> skills = if (k in skills) skills - k else skills + k; saved = null }, { volunteer = it; saved = null })
            Spacer(Modifier.height(6.dp))
            PrimaryButton(saved ?: "Save skills", {
                scope.launch { saved = if (vm.repo.saveSkills(skills.toList(), volunteer)) "Saved" else "Not saved: no network" }
            }, Modifier.fillMaxWidth())
        }
    }
}

/** What the server holds about me, and "Delete my data" (right to erasure). */
@Composable
private fun PrivacyCard(vm: MainViewModel) {
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var data by remember { mutableStateOf<org.json.JSONObject?>(null) }
    var confirm by remember { mutableStateOf(false) }
    AppCard {
        Eyebrow("Your data")
        Text("Your location is stored only during a declared emergency and deleted automatically 30 days after it ends.",
            style = MaterialTheme.typography.bodySmall, color = P.ink2)
        Spacer(Modifier.height(6.dp))
        data?.let { d ->
            val loc = d.optJSONObject("locations")
            val prof = d.optJSONObject("profile")
            Text(buildString {
                append("Profile: ").append(prof?.keys()?.asSequence()?.joinToString(", ") ?: "-").append("\n")
                append("Locations stored: ").append(loc?.optInt("count") ?: 0).append("\n")
                append("Shelter check-ins: ").append(d.optInt("checkins")).append(" · reports: ").append(d.optInt("reports"))
            }, style = MaterialTheme.typography.bodySmall, color = P.ink)
            Spacer(Modifier.height(6.dp))
        }
        SecondaryButton("What is stored about me", { scope.launch { data = vm.repo.myData() } }, Modifier.fillMaxWidth())
        Spacer(Modifier.height(6.dp))
        SecondaryButton("Delete my data", { confirm = true }, Modifier.fillMaxWidth())
    }
    if (confirm) androidx.compose.material3.AlertDialog(
        onDismissRequest = { confirm = false },
        title = { Text("Delete all your data?") },
        text = { Text("Your account, locations, check-ins and skills are deleted from the command center. Rescue teams will no longer find you through this app.") },
        confirmButton = { androidx.compose.material3.TextButton(onClick = { confirm = false; vm.deleteMe { android.os.Process.killProcess(android.os.Process.myPid()) } }) { Text("Delete", color = P.red) } },
        dismissButton = { androidx.compose.material3.TextButton(onClick = { confirm = false }) { Text("Keep") } },
    )
}
