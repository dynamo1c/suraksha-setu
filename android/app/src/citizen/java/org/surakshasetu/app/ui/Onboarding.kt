package org.surakshasetu.app.ui

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.location.LocationManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.BatteryChargingFull
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.FamilyRestroom
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.MyLocation
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.Shield
import androidx.compose.material.icons.outlined.Sms
import androidx.compose.material.icons.outlined.WifiOff
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import org.surakshasetu.app.data.DemoPlace
import org.surakshasetu.app.data.Repo
import org.surakshasetu.app.ui.theme.AppCard
import org.surakshasetu.app.ui.theme.Eyebrow
import org.surakshasetu.app.ui.theme.IconBadge
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.PrimaryButton
import org.surakshasetu.app.ui.theme.SecondaryButton

/**
 * First start: Welcome + privacy promise -> your details -> permissions, one at a time, each saying
 * why -> family (share your code / join / add a member without a smartphone) -> Home.
 * A registered person who has not finished (app closed half way) resumes at the permissions step.
 */
@Composable
fun Onboarding(vm: MainViewModel, registered: Boolean) {
    var step by rememberSaveable { mutableIntStateOf(if (registered) 2 else 0) }
    Column(Modifier.fillMaxSize().background(P.bg)) {
        LinearProgressIndicator(progress = { (step + 1) / 4f }, modifier = Modifier.fillMaxWidth(), color = P.blue, trackColor = P.line)
        when (step) {
            0 -> Welcome(onGateway = { vm.setRole("gateway") }) { step = 1 }
            1 -> Details(vm) { step = 2 }
            2 -> Permissions { step = 3 }
            else -> FamilyStep(vm) { vm.finishOnboarding() }
        }
    }
}

@Composable
private fun Page(title: String, subtitle: String, bottom: @Composable () -> Unit, content: @Composable () -> Unit) {
    Column(Modifier.fillMaxSize().imePadding()) {
        Column(
            Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp, vertical = 24.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Text(title, style = MaterialTheme.typography.headlineMedium, color = P.ink)
            Text(subtitle, style = MaterialTheme.typography.bodyLarge, color = P.muted)
            Spacer(Modifier.height(4.dp))
            content()
        }
        Column(Modifier.fillMaxWidth().background(P.surface).padding(16.dp)) { bottom() }
    }
}

// ---------- 1. welcome + privacy ----------

@Composable
private fun Welcome(onGateway: () -> Unit, next: () -> Unit) {
    Page(
        "Suraksha Setu",
        "Your local weather, rivers and safety guide every day. In a cyclone or flood it becomes your guide to safety, even with no internet.",
        bottom = {
            PrimaryButton("I agree, continue", next, Modifier.fillMaxWidth())
            androidx.compose.material3.TextButton(onClick = onGateway, modifier = Modifier.fillMaxWidth()) {
                Text("Command center: set up this phone as the SMS gateway")
            }
        },
    ) {
        WelcomeHero()
        Eyebrow("Our promise")
        Promise(Icons.Outlined.Lock, "Location only during an emergency",
            "Your location is shared only while the government has declared an emergency for your area, and only to rescue teams. At other times it never leaves your phone.")
        Promise(Icons.Outlined.FamilyRestroom, "Families stay together",
            "Everyone with your family code is sent to the same shelter.")
        Promise(Icons.Outlined.WifiOff, "Works with no internet",
            "Maps and shelters are saved on your phone. With no data, the app uses SMS; with nothing at all, it waits and sends later.")
        Promise(Icons.Outlined.Shield, "Your details help rescue",
            "Age, medical notes and blood group are seen only by officials and shelter staff, to bring the right help and supplies.")
    }
}

/** The first screen's banner: the bridge between the command center and this phone, and what keeps it up. */
@Composable
private fun WelcomeHero() {
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp))
            .background(Brush.linearGradient(listOf(Color(0xFF0F172A), Color(0xFF1D4ED8))))
            .padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(52.dp).clip(RoundedCornerShape(14.dp)).background(Color.White.copy(alpha = 0.14f)), contentAlignment = Alignment.Center) {
                Icon(Icons.Outlined.Shield, null, tint = Color.White, modifier = Modifier.size(30.dp))
            }
            Spacer(Modifier.width(14.dp))
            Column {
                Text("SURAKSHA SETU", color = Color(0xFF93C5FD), fontSize = 12.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.5.sp)
                Text("A safety bridge to your phone", color = Color.White, fontSize = 19.sp, fontWeight = FontWeight.Bold)
            }
        }
        Text("Cyclone and flood alerts, your shelter and a safe route, and help that knows where you are.",
            color = Color(0xFFDBEAFE), fontSize = 14.sp, lineHeight = 20.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(Icons.Outlined.WifiOff to "Offline", Icons.Outlined.Sms to "SMS", Icons.Outlined.FamilyRestroom to "Families").forEach { (ic, t) ->
                Row(Modifier.clip(RoundedCornerShape(50)).background(Color.White.copy(alpha = 0.12f)).padding(horizontal = 10.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Icon(ic, null, tint = Color.White, modifier = Modifier.size(15.dp))
                    Spacer(Modifier.width(5.dp))
                    Text(t, color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                }
            }
        }
    }
}

@Composable
private fun Promise(icon: ImageVector, title: String, text: String) {
    Row(verticalAlignment = Alignment.Top) {
        IconBadge(icon, P.blue, P.blueSoft)
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleSmall, color = P.ink)
            Text(text, style = MaterialTheme.typography.bodySmall, color = P.muted)
        }
    }
}

// ---------- 2. details ----------

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Details(vm: MainViewModel, next: () -> Unit) {
    val ctx = LocalContext.current
    val prefs = vm.repo.prefs
    var server by rememberSaveable { mutableStateOf(prefs.serverUrl) }
    var name by rememberSaveable { mutableStateOf(prefs.name) }
    var phone by rememberSaveable { mutableStateOf(prefs.phone) }
    var age by rememberSaveable { mutableStateOf("") }
    var gender by rememberSaveable { mutableStateOf<String?>(null) }
    var blood by rememberSaveable { mutableStateOf<String?>(null) }
    var address by rememberSaveable { mutableStateOf("") }
    var pin by rememberSaveable { mutableStateOf("") }
    var medical by rememberSaveable { mutableStateOf("") }
    var cName by rememberSaveable { mutableStateOf("") }
    var cPhone by rememberSaveable { mutableStateOf("") }
    var homeLat by rememberSaveable { mutableStateOf<Double?>(null) }
    var homeLon by rememberSaveable { mutableStateOf<Double?>(null) }
    var showServer by rememberSaveable { mutableStateOf(false) }
    var skills by rememberSaveable { mutableStateOf(setOf<String>()) }
    var volunteer by rememberSaveable { mutableStateOf(false) }
    val askLoc = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        currentLatLon(ctx)?.let { (a, o) -> homeLat = a; homeLon = o }
    }

    val valid = name.isNotBlank() && phone.length == 10 && phone.first() in "6789" &&
        (cPhone.isEmpty() || cPhone.length == 10) && (pin.isEmpty() || pin.length == 6)

    Page(
        "About you",
        "Saved securely on the command center. Only your name and phone are required.",
        bottom = {
            vm.formError?.let { Text(it, color = P.red, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(bottom = 8.dp)) }
            PrimaryButton(if (vm.busy) "Saving..." else "Continue", {
                prefs.serverUrl = server
                vm.register(Repo.RegisterForm(name, phone, age.toIntOrNull(), gender, blood, medical, address, pin.ifBlank { null },
                    cName, cPhone, homeLat, homeLon, skills = skills.toList(), volunteer = volunteer), next)
            }, Modifier.fillMaxWidth(), enabled = valid && !vm.busy)
        },
    ) {
        Field(name, { name = it }, "Full name")
        Field(phone, { phone = it.filter(Char::isDigit).take(10) }, "Mobile number", KeyboardType.Phone,
            "This phone's own number: SMS reports are matched to you by it")
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Field(age, { age = it.filter(Char::isDigit).take(3) }, "Age", KeyboardType.Number, modifier = Modifier.weight(1f))
            Field(pin, { pin = it.filter(Char::isDigit).take(6) }, "PIN code", KeyboardType.Number, modifier = Modifier.weight(1.4f))
        }
        Eyebrow("Gender")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("female" to "Female", "male" to "Male", "other" to "Other", "undisclosed" to "Prefer not to say").forEach { (k, l) ->
                FilterChip(gender == k, { gender = k }, { Text(l) })
            }
        }
        Field(address, { address = it.take(200) }, "Address (house, street, area)")
        Eyebrow("Home location")
        AppCard(padding = 12.dp) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.Home, null, tint = if (homeLat != null) P.green else P.muted)
                Spacer(Modifier.width(10.dp))
                Text(if (homeLat != null) "Home set: %.4f, %.4f".format(homeLat, homeLon) else "Used only to warn you about your area",
                    Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, color = P.muted)
                TextButton(onClick = {
                    if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED)
                        currentLatLon(ctx)?.let { (a, o) -> homeLat = a; homeLon = o }
                    else askLoc.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
                }) { Text("I'm at home now") }
            }
        }
        Eyebrow("For rescue and shelter staff (optional)")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-").forEach { b ->
                FilterChip(blood == b, { blood = if (blood == b) null else b }, { Text(b) })
            }
        }
        Field(medical, { medical = it.take(200) }, "Medical needs (e.g. diabetic, wheelchair, asthma)")
        Eyebrow("Skills you can offer in an emergency (optional)")
        SkillsPicker(skills, volunteer, { k -> skills = if (k in skills) skills - k else skills + k }, { volunteer = it })
        Eyebrow("Emergency contact (optional)")
        Field(cName, { cName = it.take(80) }, "Name")
        Field(cPhone, { cPhone = it.filter(Char::isDigit).take(10) }, "Phone", KeyboardType.Phone)
        TextButton(onClick = { showServer = !showServer }) { Text(if (showServer) "Hide connection settings" else "Connection settings") }
        if (showServer) Field(server, { server = it }, "Command center address", supporting = "e.g. http://192.168.1.20:8000 · emulator http://10.0.2.2:8000")
    }
}

@Composable
private fun Field(
    value: String, onChange: (String) -> Unit, label: String, type: KeyboardType = KeyboardType.Text,
    supporting: String? = null, modifier: Modifier = Modifier.fillMaxWidth(),
) {
    OutlinedTextField(
        value, onChange, modifier = modifier, label = { Text(label) }, singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = type), shape = RoundedCornerShape(12.dp),
        supportingText = supporting?.let { { Text(it) } },
    )
}

@SuppressLint("MissingPermission")
private fun currentLatLon(ctx: Context): Pair<Double, Double>? = runCatching {
    val lm = ctx.getSystemService(LocationManager::class.java)
    lm.getProviders(true).mapNotNull { lm.getLastKnownLocation(it) }.maxByOrNull { it.time }?.let { DemoPlace.apply(ctx, it.latitude, it.longitude) }
}.getOrNull()

// ---------- 3. permissions, one by one ----------

private data class Perm(val icon: ImageVector, val title: String, val why: String, val perms: Array<String>?, val special: String? = null)

@Composable
private fun Permissions(next: () -> Unit) {
    val ctx = LocalContext.current
    val list = remember {
        buildList {
            add(Perm(Icons.Outlined.MyLocation, "Location",
                "To show weather and shelters near you, and, only during a declared emergency, to let rescue teams find you.",
                arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)))
            if (Build.VERSION.SDK_INT >= 33) add(Perm(Icons.Outlined.Notifications, "Notifications",
                "So an emergency alert or a route change reaches you even when the app is closed.",
                arrayOf(Manifest.permission.POST_NOTIFICATIONS)))
            add(Perm(Icons.Outlined.Sms, "SMS",
                "When there is no internet, the app sends your reports and help requests by SMS, and receives emergency alerts and new routes by SMS.",
                arrayOf(Manifest.permission.SEND_SMS, Manifest.permission.RECEIVE_SMS)))
            add(Perm(Icons.Outlined.Call, "Phone calls", "One tap calls 112, 108, 101, 1070, 1077 and your shelter.",
                arrayOf(Manifest.permission.CALL_PHONE)))
            if (Build.VERSION.SDK_INT >= 29) add(Perm(Icons.Outlined.MyLocation, "Location in the background",
                "Choose \"Allow all the time\". Still only during a declared emergency: rescue teams can then find you even when the phone is in your pocket.",
                arrayOf(Manifest.permission.ACCESS_BACKGROUND_LOCATION)))
            add(Perm(Icons.Outlined.BatteryChargingFull, "Keep working in battery saver",
                "So the app can wake up and switch to emergency mode when an emergency is declared.", null, "battery"))
        }
    }
    var i by rememberSaveable { mutableIntStateOf(0) }
    fun advance() { if (i < list.size - 1) i++ else next() }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { advance() }
    val p = list[i]
    val granted = when {
        p.special == "battery" -> ctx.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(ctx.packageName)
        else -> p.perms!!.all { ContextCompat.checkSelfPermission(ctx, it) == PackageManager.PERMISSION_GRANTED }
    }
    Page(
        "Permissions (${i + 1} of ${list.size})",
        "Each one is explained. You can change them later in Settings.",
        bottom = {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                SecondaryButton("Not now", { advance() }, Modifier.weight(1f))
                PrimaryButton(if (granted) "Next" else "Allow", {
                    when {
                        granted -> advance()
                        p.special == "battery" -> { requestBatteryExemption(ctx); advance() }
                        else -> launcher.launch(p.perms!!)
                    }
                }, Modifier.weight(1f))
            }
        },
    ) {
        Spacer(Modifier.height(20.dp))
        Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) { IconBadge(p.icon, P.blue, P.blueSoft, 96.dp) }
        Spacer(Modifier.height(8.dp))
        Text(p.title, style = MaterialTheme.typography.headlineSmall, color = P.ink, modifier = Modifier.fillMaxWidth())
        Text(p.why, style = MaterialTheme.typography.bodyLarge, color = P.muted)
        if (granted) Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Outlined.CheckCircle, null, tint = P.green, modifier = Modifier.size(20.dp))
            Spacer(Modifier.width(6.dp)); Text("Allowed", color = P.green, style = MaterialTheme.typography.labelLarge)
        }
    }
}

@SuppressLint("BatteryLife")
fun requestBatteryExemption(ctx: Context) {
    runCatching {
        ctx.startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:${ctx.packageName}")))
    }
}

// ---------- 4. family ----------

@Composable
private fun FamilyStep(vm: MainViewModel, done: () -> Unit) {
    Page(
        "Your household",
        "Everyone with the same family code is kept together and sent to the same shelter. Share your code, or join a family member's.",
        bottom = { PrimaryButton("Finish", done, Modifier.fillMaxWidth()) },
    ) {
        FamilyCodeCard(vm)
        AddMemberCard(vm)
        Text("You can do this later from the Family tab.", style = MaterialTheme.typography.bodySmall, color = P.muted,
            modifier = Modifier.clip(RoundedCornerShape(8.dp)))
    }
}
