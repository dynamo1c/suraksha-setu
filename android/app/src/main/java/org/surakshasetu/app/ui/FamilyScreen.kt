package org.surakshasetu.app.ui

import android.content.Intent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.PersonAdd
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material.icons.outlined.Smartphone
import androidx.compose.material.icons.outlined.Sms
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.surakshasetu.app.data.Member
import org.surakshasetu.app.ui.theme.AppCard
import org.surakshasetu.app.ui.theme.EmptyState
import org.surakshasetu.app.ui.theme.Eyebrow
import org.surakshasetu.app.ui.theme.ListRow
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.Pill
import org.surakshasetu.app.ui.theme.PrimaryButton
import org.surakshasetu.app.ui.theme.SecondaryButton
import org.surakshasetu.app.ui.theme.levelColor
import org.surakshasetu.app.ui.theme.levelSoft

/** Family tab: the code to share, members (and their status during an emergency), add / join. */
@Composable
fun FamilyScreen(vm: MainViewModel) {
    val family by vm.family.collectAsStateWithLifecycle()
    LaunchedEffect(Unit) { vm.repo.fetchFamily() }
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        FamilyCodeCard(vm)
        AppCard {
            Eyebrow("Members")
            Spacer(Modifier.height(6.dp))
            val members = family?.members.orEmpty()
            if (members.isEmpty()) EmptyState(Icons.Outlined.Groups, "No members loaded",
                "Connect to the internet to load your family. Saved members show here offline.")
            members.forEach { MemberRow(it, family?.emergency == true) { vm.removeMember(it.id) } }
        }
        AddMemberCard(vm)
        Spacer(Modifier.height(24.dp))
    }
}

/** What a member's status means, in words. */
fun statusText(s: String?, shelter: String?): Pair<String, String> = when (s) {
    "help" -> "Needs help" to "HELP"
    "shelter" -> "At ${shelter ?: "a shelter"}" to "SHELTER"
    "safe" -> "Safe" to "SAFE"
    "at_risk" -> "May be at risk" to "AT_RISK"
    "ok" -> "Reporting" to "OK"
    "unknown" -> "Not heard from" to "UNKNOWN"
    else -> "" to ""
}

@Composable
private fun MemberRow(m: Member, emergency: Boolean, onRemove: () -> Unit) {
    val sub = buildList {
        m.relation?.takeIf { it.isNotBlank() && it != "self" }?.let { add(it.replaceFirstChar(Char::uppercase)) }
        m.age?.let { add("$it yrs") }
        add(if (m.smartphone) "App" else "SMS only")
    }.joinToString(" · ")
    ListRow(if (m.smartphone) Icons.Outlined.Smartphone else Icons.Outlined.Sms, if (m.me) P.blue else P.teal,
        if (m.me) "${m.name} (you)" else m.name, sub) {
        if (emergency && m.status != null) {
            val (t, lvl) = statusText(m.status, m.shelter)
            Pill(t, levelColor(lvl), levelSoft(lvl))
        } else if (!m.me && !m.smartphone) {
            IconButton(onClick = onRemove) { Icon(Icons.Outlined.Close, "Remove", tint = P.faint) }
        }
    }
}

@Composable
fun FamilyCodeCard(vm: MainViewModel) {
    val ctx = LocalContext.current
    val link by vm.link.collectAsStateWithLifecycle()
    var joining by rememberSaveable { mutableStateOf(false) }
    var code by rememberSaveable { mutableStateOf("") }
    val mine = link.groupCode
    AppCard(tint = P.blueSoft) {
        Eyebrow("Your family code", color = P.blue)
        Spacer(Modifier.height(4.dp))
        Text(mine ?: "------", fontSize = 34.sp, fontWeight = FontWeight.Bold, letterSpacing = 6.sp, color = P.ink,
            fontFamily = FontFamily.Monospace)
        Text("Family members type this code in their app (Family → Join a family).", style = MaterialTheme.typography.bodySmall, color = P.muted)
        Spacer(Modifier.height(10.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            PrimaryButton("Share", {
                ctx.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT,
                    "Join our family in Suraksha Setu so we are sent to the same shelter in an emergency. Family code: $mine"),
                    "Share family code"))
            }, Modifier.weight(1f), enabled = mine != null, icon = Icons.Outlined.Share)
            SecondaryButton(if (joining) "Cancel" else "Join a family", { joining = !joining }, Modifier.weight(1f))
        }
        if (joining) {
            Spacer(Modifier.height(10.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(code, { code = it.uppercase().filter(Char::isLetterOrDigit).take(6) }, Modifier.weight(1f),
                    label = { Text("6-letter code") }, singleLine = true, shape = RoundedCornerShape(12.dp))
                Spacer(Modifier.width(8.dp))
                TextButton(onClick = { vm.joinFamily(code) { if (it) joining = false } }, enabled = code.length == 6 && !vm.busy) { Text("Join") }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun AddMemberCard(vm: MainViewModel) {
    var open by rememberSaveable { mutableStateOf(false) }
    var name by rememberSaveable { mutableStateOf("") }
    var phone by rememberSaveable { mutableStateOf("") }
    var age by rememberSaveable { mutableStateOf("") }
    var relation by rememberSaveable { mutableStateOf("parent") }
    AppCard {
        ListRow(Icons.Outlined.PersonAdd, P.teal, "Add a member without a smartphone",
            "Parents or grandparents with a keypad phone: they stay with you, and their SMS (SAFE, HELP) is recognised.",
            onClick = { open = !open })
        if (open) {
            Spacer(Modifier.height(8.dp))
            OutlinedTextField(name, { name = it.take(80) }, Modifier.fillMaxWidth(), label = { Text("Name") }, singleLine = true,
                shape = RoundedCornerShape(12.dp))
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(phone, { phone = it.filter(Char::isDigit).take(10) }, Modifier.weight(1.6f), label = { Text("Their phone") },
                    singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone), shape = RoundedCornerShape(12.dp))
                OutlinedTextField(age, { age = it.filter(Char::isDigit).take(3) }, Modifier.weight(1f), label = { Text("Age") },
                    singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), shape = RoundedCornerShape(12.dp))
            }
            Spacer(Modifier.height(8.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("parent", "grandparent", "spouse", "child", "sibling", "other").forEach { r ->
                    FilterChip(relation == r, { relation = r }, { Text(r.replaceFirstChar(Char::uppercase)) })
                }
            }
            Spacer(Modifier.height(8.dp))
            PrimaryButton("Add to family", {
                vm.addMember(name, phone, age.toIntOrNull(), relation) { ok -> if (ok) { name = ""; phone = ""; age = ""; open = false } }
            }, Modifier.fillMaxWidth(), enabled = name.isNotBlank() && phone.length == 10 && !vm.busy, icon = Icons.Outlined.Person)
        }
    }
}
