package org.surakshasetu.app.ui.theme

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import org.surakshasetu.app.data.DemoPlace

/** Settings card: present the Chennai demo from anywhere (data/DemoPlace.kt). */
@Composable
fun DemoPlaceCard(onChange: () -> Unit = {}) {
    val ctx = LocalContext.current
    var key by remember { mutableStateOf(DemoPlace.current(ctx)?.key) }
    fun pick(k: String?) { DemoPlace.set(ctx, k); key = k; onChange() }
    AppCard {
        Eyebrow("Demo location")
        Text("For presenting the Cyclone Michaung demo away from Chennai: this phone's fixes are moved to the place below, " +
            "keeping your real movement. Keep it Off in real use.", style = MaterialTheme.typography.bodySmall, color = P.muted)
        Column {
            Option("Off (real location)", key == null) { pick(null) }
            DemoPlace.PLACES.forEach { p -> Option(p.label, key == p.key) { pick(p.key) } }
        }
    }
}

@Composable
private fun Option(label: String, on: Boolean, click: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = click), verticalAlignment = Alignment.CenterVertically) {
        RadioButton(on, click)
        Text(label, style = MaterialTheme.typography.bodyMedium, color = if (on) P.ink else P.muted)
    }
}
