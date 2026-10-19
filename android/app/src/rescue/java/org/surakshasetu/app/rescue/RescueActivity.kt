package org.surakshasetu.app.rescue

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Text
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import org.surakshasetu.app.ui.theme.SurakshaTheme

/** Rescue team app: placeholder until the team app is built (docs/RESCUE_CONTRACT.md). */
class RescueActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            SurakshaTheme(dark = false) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { Text("Suraksha Rescue") }
            }
        }
    }
}
