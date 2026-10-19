package org.surakshasetu.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckBox
import androidx.compose.material.icons.outlined.CheckBoxOutlineBlank
import androidx.compose.material.icons.outlined.Cyclone
import androidx.compose.material.icons.outlined.ExpandLess
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.Flood
import androidx.compose.material.icons.outlined.Landslide
import androidx.compose.material.icons.outlined.LocalHospital
import androidx.compose.material.icons.outlined.Sms
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import org.surakshasetu.app.ui.theme.AppCard
import org.surakshasetu.app.ui.theme.Eyebrow
import org.surakshasetu.app.ui.theme.IconBadge
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.PrimaryButton

/** Prepare: offline safety protocols, go-bag checklist, family plan, SMS commands, first aid. All on the phone. */
@Composable
fun PrepareScreen(vm: MainViewModel) {
    var tab by rememberSaveable { mutableStateOf("protocols") }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf("protocols" to "Safety protocols", "bag" to "Go-bag", "plan" to "Family plan", "sms" to "No network?", "aid" to "First aid")
                .forEach { (k, l) -> FilterChip(tab == k, { tab = k }, { Text(l) }) }
        }
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            when (tab) {
                "protocols" -> Protocols()
                "bag" -> GoBag(vm)
                "plan" -> FamilyPlan(vm)
                "sms" -> SmsCommands(vm)
                else -> FirstAid()
            }
            Spacer(Modifier.height(24.dp))
        }
    }
}

// ---------- protocols ----------

private data class Hazard(val key: String, val name: String, val icon: androidx.compose.ui.graphics.vector.ImageVector,
                          val before: List<String>, val during: List<String>, val after: List<String>)

private val HAZARDS = listOf(
    Hazard("cyclone", "Cyclone", Icons.Outlined.Cyclone,
        before = listOf(
            "Follow IMD warnings: Yellow = be aware, Orange = be prepared, Red = take action.",
            "Charge your phone and power bank. Keep this app registered: it saves shelters and maps for offline use.",
            "Pack the go-bag. Put papers, money and medicines in a plastic bag.",
            "Know your shelter and the route to it. Leave early, in daylight, with your family, when told to.",
            "Tie down or bring in loose things (tin sheets, pots) that wind can throw. Close windows and doors.",
            "Store drinking water (3 litres per person per day) and dry food for 3 days.",
        ),
        during = listOf(
            "Stay inside a strong building, away from windows. Lie low if the roof starts to go.",
            "The calm 'eye' is NOT the end: the wind returns from the other side within an hour.",
            "Switch off the main electricity and gas if water enters.",
            "Do not go near the sea, rivers or fallen electric lines.",
            "If you are in danger, press NEED HELP: it works by SMS when there is no internet.",
        ),
        after = listOf(
            "Wait for the official all-clear before going out.",
            "Watch for fallen wires, weak walls, broken glass and snakes.",
            "Drink only boiled or bottled water. Throw away food that touched floodwater.",
            "Mark yourself safe in the app so your family and officials know.",
        )),
    Hazard("flood", "Flood", Icons.Outlined.Flood,
        before = listOf(
            "Know if your house is in a low-lying area or near a lake, river or canal.",
            "Move valuables, papers and medicines to a high shelf or the upper floor.",
            "Keep the go-bag ready and the vehicle fuelled. Park on higher ground.",
            "Plan two ways out of your street, in case one floods.",
        ),
        during = listOf(
            "Move to the upper floor or terrace. Do not wait for water to enter.",
            "Do not walk in moving water: 15 cm can knock you down. Do not drive through it: 60 cm floats a car.",
            "Stay away from open drains and manholes (hidden under the water) and from electric poles.",
            "If trapped: go to the highest point, wave a bright cloth or torch, press NEED HELP.",
        ),
        after = listOf(
            "Do not switch on electricity until an electrician checks the wiring.",
            "Clean and disinfect everything that got wet. Watch for fever and diarrhoea.",
            "Report flooded roads in the app (Report what you see) to help others.",
        )),
    Hazard("landslide", "Landslide", Icons.Outlined.Landslide,
        before = listOf(
            "In hilly areas, watch for new cracks in walls or ground, tilting trees and poles, muddy springs.",
            "During very heavy rain (red alert), move away from steep slopes and stream banks.",
            "Know a safe open place on stable ground to go to.",
        ),
        during = listOf(
            "Listen for rumbling, cracking trees or rocks knocking: leave at once, sideways from the slide path.",
            "Do not cross a stream or bridge carrying mud and debris.",
            "If you cannot escape, curl into a ball and protect your head.",
        ),
        after = listOf(
            "Stay away: more slides often follow. Help rescue teams by reporting where people may be trapped.",
            "Report blocked roads and landslides in the app.",
        )),
)

@Composable
private fun Protocols() {
    var open by rememberSaveable { mutableStateOf("cyclone") }
    var phase by rememberSaveable { mutableStateOf("before") }
    HAZARDS.forEach { h ->
        AppCard(onClick = { open = if (open == h.key) "" else h.key }) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                IconBadge(h.icon, P.blue, P.blueSoft); Spacer(Modifier.width(12.dp))
                Text(h.name, style = MaterialTheme.typography.titleMedium, color = P.ink, modifier = Modifier.weight(1f))
                Icon(if (open == h.key) Icons.Outlined.ExpandLess else Icons.Outlined.ExpandMore, null, tint = P.muted)
            }
            if (open == h.key) {
                Spacer(Modifier.height(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("before" to "Before", "during" to "During", "after" to "After").forEach { (k, l) ->
                        FilterChip(phase == k, { phase = k }, { Text(l) })
                    }
                }
                Spacer(Modifier.height(6.dp))
                val lines = when (phase) { "before" -> h.before; "during" -> h.during; else -> h.after }
                lines.forEachIndexed { i, t -> Step(i + 1, t) }
            }
        }
    }
    Text("Based on NDMA guidelines for cyclones, floods and landslides.", style = MaterialTheme.typography.labelSmall, color = P.faint)
}

@Composable
private fun Step(n: Int, text: String) {
    Row(Modifier.padding(vertical = 5.dp), verticalAlignment = Alignment.Top) {
        Text(if (n > 0) "$n" else "?", color = P.blue, fontWeight = FontWeight.Bold,
            modifier = Modifier.clip(RoundedCornerShape(50)).background(P.blueSoft).padding(horizontal = 8.dp, vertical = 2.dp))
        Spacer(Modifier.width(10.dp))
        Text(text, style = MaterialTheme.typography.bodyMedium, color = P.ink2)
    }
}

// ---------- go-bag ----------

val GO_BAG = listOf(
    "Drinking water (3 L per person)", "Dry food for 3 days (biscuits, poha, dates)", "Medicines for 1 week + prescriptions",
    "Torch + spare batteries", "Power bank, charged", "ID papers, ration card, bank papers in a plastic bag",
    "Some cash in small notes", "Change of clothes + rain cover", "First aid kit", "Whistle (to call for help)",
    "Baby food / milk, if needed", "Sanitary pads, soap, masks", "Copies of family phone numbers on paper", "Candles + matches in a plastic bag",
)

@Composable
private fun GoBag(vm: MainViewModel) {
    var have by rememberSaveable { mutableStateOf(vm.repo.prefs.goBag) }
    AppCard {
        Eyebrow("Go-bag: ${have.size} of ${GO_BAG.size} packed")
        Text("Keep one bag ready per family, near the door. Tick what is already packed.", style = MaterialTheme.typography.bodySmall, color = P.muted)
        Spacer(Modifier.height(6.dp))
        GO_BAG.forEach { item ->
            val on = item in have
            Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).clickable {
                have = if (on) have - item else have + item
                vm.repo.prefs.goBag = have
            }.padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(if (on) Icons.Outlined.CheckBox else Icons.Outlined.CheckBoxOutlineBlank, null, tint = if (on) P.green else P.faint)
                Spacer(Modifier.width(12.dp))
                Text(item, color = if (on) P.muted else P.ink, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

// ---------- family plan ----------

@Composable
private fun FamilyPlan(vm: MainViewModel) {
    val prefs = vm.repo.prefs
    var meet by rememberSaveable { mutableStateOf(prefs.meetingPoint) }
    var contact by rememberSaveable { mutableStateOf(prefs.outOfAreaContact) }
    var saved by rememberSaveable { mutableStateOf(false) }
    AppCard {
        Eyebrow("Family plan")
        Text("Agree this with your family now. Networks fail in a disaster: everyone must know what to do without calling.",
            style = MaterialTheme.typography.bodySmall, color = P.muted)
        Spacer(Modifier.height(10.dp))
        OutlinedTextField(meet, { meet = it.take(160); saved = false }, Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp),
            label = { Text("If we get separated, we meet at") }, placeholder = { Text("e.g. the temple near the bus stand") })
        Spacer(Modifier.height(8.dp))
        OutlinedTextField(contact, { contact = it.take(160); saved = false }, Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp),
            label = { Text("Relative outside the area everyone calls") }, placeholder = { Text("e.g. Uncle Ravi, Madurai, 98xxxxxx10") })
        Spacer(Modifier.height(10.dp))
        PrimaryButton(if (saved) "Saved" else "Save plan", {
            prefs.meetingPoint = meet.trim(); prefs.outOfAreaContact = contact.trim(); saved = true
        }, Modifier.fillMaxWidth())
        Spacer(Modifier.height(8.dp))
        listOf(
            "Who picks up the children from school?",
            "Who helps the elderly or disabled family members leave?",
            "Where are the go-bag, torch and important papers kept?",
            "Teach everyone the SMS commands (see \"No network?\").",
        ).forEach { Step(0, it) }
    }
}

// ---------- SMS commands ----------

@Composable
private fun SmsCommands(vm: MainViewModel) {
    val gw = vm.repo.prefs.gatewayNumber.ifBlank { "the command center number" }
    AppCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconBadge(Icons.Outlined.Sms, P.teal); Spacer(Modifier.width(12.dp))
            Column {
                Text("No internet? Use SMS", style = MaterialTheme.typography.titleMedium, color = P.ink)
                Text("Works on any phone, even a keypad phone. Send to $gw.", style = MaterialTheme.typography.bodySmall, color = P.muted)
            }
        }
        Spacer(Modifier.height(10.dp))
        listOf(
            "SAFE" to "I am safe.",
            "HELP water inside house" to "I need help. Add a few words: what, how many people.",
            "SHELTER 600042" to "Which shelter is for my PIN code?",
            "STATUS" to "What is happening now?",
        ).forEach { (cmd, what) ->
            Row(Modifier.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(cmd, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold, color = P.ink,
                    modifier = Modifier.clip(RoundedCornerShape(8.dp)).background(P.surface2).padding(horizontal = 10.dp, vertical = 6.dp))
                Spacer(Modifier.width(10.dp))
                Text(what, style = MaterialTheme.typography.bodySmall, color = P.muted)
            }
        }
        Text("This app does it by itself: with no data it sends your reports as short coded SMS, and receives emergency alerts and new routes by SMS.",
            style = MaterialTheme.typography.bodySmall, color = P.muted, modifier = Modifier.padding(top = 8.dp))
    }
}

// ---------- first aid ----------

@Composable
private fun FirstAid() {
    listOf(
        "Bleeding" to listOf("Press hard on the wound with a clean cloth for 10 minutes.", "Raise the injured part above the heart.", "Do not remove a cloth soaked with blood: add another on top."),
        "Drowning" to listOf("Get the person out of the water without going in yourself if you can (throw a rope, use a stick).",
            "If not breathing: call 108, give 30 chest presses (hard, fast, centre of chest) and 2 breaths, repeat."),
        "Electric shock" to listOf("Do not touch the person until the power is off, or push them away with dry wood.", "Check breathing; start chest presses if needed. Call 108."),
        "Snake bite" to listOf("Keep the person still and calm; keep the bitten limb below the heart.", "Remove rings and tight clothes. No cutting, sucking or tight tying.", "Go to a hospital at once (108)."),
        "Fever / diarrhoea after floods" to listOf("Drink ORS (1 litre boiled water + 6 tsp sugar + 1/2 tsp salt).", "Seek a doctor for high fever, blood in stool or a child who will not drink."),
    ).forEach { (t, lines) ->
        AppCard {
            Row(verticalAlignment = Alignment.CenterVertically) {
                IconBadge(Icons.Outlined.LocalHospital, P.red, P.redSoft, 36.dp); Spacer(Modifier.width(12.dp))
                Text(t, style = MaterialTheme.typography.titleMedium, color = P.ink)
            }
            Spacer(Modifier.height(6.dp))
            lines.forEachIndexed { i, l -> Step(i + 1, l) }
        }
    }
    Spacer(Modifier.size(1.dp))
}
