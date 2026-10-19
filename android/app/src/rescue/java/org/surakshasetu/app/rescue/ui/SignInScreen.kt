package org.surakshasetu.app.rescue.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Login
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Shield
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.surakshasetu.app.ui.theme.AppCard
import org.surakshasetu.app.ui.theme.IconBadge
import org.surakshasetu.app.ui.theme.P

/** Team sign-in: server, the 6-character team code from the dashboard, the member's name and phone. */
@Composable
fun SignInScreen(vm: RescueViewModel) {
    val p = vm.repo.prefs
    var server by rememberSaveable { mutableStateOf(p.serverUrl) }
    var code by rememberSaveable { mutableStateOf(p.teamCode) }
    var name by rememberSaveable { mutableStateOf(p.memberName) }
    var phone by rememberSaveable { mutableStateOf(p.memberPhone) }
    var error by rememberSaveable { mutableStateOf<String?>(null) }
    val busy by vm.busy.collectAsStateWithLifecycle()
    val reason by vm.signOutReason.collectAsStateWithLifecycle()
    val queued = vm.repo.outbox.pendingItems().size
    val phoneOk = phone.filter(Char::isDigit).length >= 10
    val ok = code.trim().length >= 4 && name.isNotBlank() && phoneOk && server.startsWith("http")

    Column(Modifier.fillMaxSize().background(P.bg).verticalScroll(rememberScrollState()).padding(20.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconBadge(Icons.Outlined.Shield, P.blue, size = 52.dp)
            Spacer(Modifier.width(14.dp))
            Column {
                Text("Suraksha Rescue", style = MaterialTheme.typography.headlineMedium, color = P.ink)
                Text("For rescue teams of the command center", color = P.muted)
            }
        }
        Gap(18)
        if (reason != null) { Banner("Signed out", reason!!, P.amber, P.amberSoft, Icons.Outlined.Info); Gap(12) }
        if (queued > 0) { Banner("$queued actions waiting", "They are kept on this phone and go out after you sign in again.",
            P.blue, P.blueSoft, Icons.Outlined.Info); Gap(12) }
        AppCard {
            Field("Team code", code, { code = it.uppercase().filter { c -> c.isLetterOrDigit() }.take(8) }, "6 letters / digits from the dashboard",
                KeyboardType.Ascii, KeyboardCapitalization.Characters)
            Field("Your name", name, { name = it.take(40) }, "Shown to the command center and the people you rescue")
            Field("Your mobile number", phone, { phone = it.filter { c -> c.isDigit() || c == '+' }.take(13) },
                "SMS from this number count as the team's", KeyboardType.Phone)
            Field("Command center address", server, { server = it.trim() }, "USB: http://127.0.0.1:8000 with adb reverse; Wi-Fi: http://<laptop IP>:8000",
                KeyboardType.Uri)
        }
        Gap(14)
        if (error != null) { Text(error!!, color = P.red, fontSize = 15.sp); Gap(10) }
        if (busy) {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(8.dp)) {
                CircularProgressIndicator(Modifier.padding(end = 12.dp), strokeWidth = 3.dp); Text("Signing in...", color = P.ink2)
            }
        } else {
            BigButton("Sign in", P.blue, icon = Icons.AutoMirrored.Outlined.Login, enabled = ok) {
                error = null
                vm.login(server, code, name, phone) { error = it }
            }
        }
        Gap(14)
        Text("Your location is shared with the command center while you are signed in and on duty. Set the team to " +
            "\"Off duty\" to stop it.", color = P.muted, fontSize = 13.sp)
    }
}

@Composable
private fun Field(label: String, value: String, onChange: (String) -> Unit, hint: String,
                  type: KeyboardType = KeyboardType.Text, caps: KeyboardCapitalization = KeyboardCapitalization.Words) {
    OutlinedTextField(value, onChange, label = { Text(label) }, supportingText = { Text(hint) }, singleLine = true,
        textStyle = MaterialTheme.typography.bodyLarge.copy(fontSize = 18.sp),
        keyboardOptions = KeyboardOptions(capitalization = caps, keyboardType = type, autoCorrectEnabled = false),
        modifier = Modifier.fillMaxWidth().padding(bottom = 4.dp))
    Spacer(Modifier.height(2.dp))
}
