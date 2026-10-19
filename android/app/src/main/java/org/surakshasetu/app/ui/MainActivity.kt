package org.surakshasetu.app.ui

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.outlined.ArrowForward
import androidx.compose.material.icons.outlined.Campaign
import androidx.compose.foundation.clickable
import androidx.compose.material.icons.outlined.Checklist
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Map
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.Shield
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import org.surakshasetu.app.ui.theme.IconBadge
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.SurakshaTheme

/**
 * Not onboarded -> Onboarding. Otherwise normal mode (Home · Map · Prepare · Family, Settings from
 * the top bar) or, while the server says an emergency is on, emergency mode (the person can step
 * back to normal mode and return).
 */
class MainActivity : ComponentActivity() {
    private val vm: MainViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            val registered by vm.registered.collectAsStateWithLifecycle()
            val role by vm.role.collectAsStateWithLifecycle()
            val onboarded by vm.onboarded.collectAsStateWithLifecycle()
            val state by vm.state.collectAsStateWithLifecycle()
            val here by vm.here.collectAsStateWithLifecycle()
            var preferNormal by rememberSaveable { mutableStateOf(false) }
            var openAnyway by rememberSaveable { mutableStateOf(false) }      // outside the area, opened from the banner
            val declared = state.tracking && state.emergency != null
            // Emergency mode only for phones in the area (judged on the phone); elsewhere a notice.
            val inside = declared && androidx.compose.runtime.remember(state, here) { vm.repo.inArea(state) }
            val emergency = declared && (inside || openAnyway)
            LaunchedEffect(inside) { if (inside) preferNormal = false }         // a new emergency here always opens emergency mode
            LaunchedEffect(declared) { if (!declared) openAnyway = false }
            // Registered just now (first start): open the live link without waiting for the next onStart.
            LaunchedEffect(registered) { if (registered) vm.startLive() }
            val dark = emergency && !preferNormal && registered && onboarded
            SurakshaTheme(dark = dark) {
                Box(Modifier.fillMaxSize().background(P.bg).safeDrawingPadding()) {
                    when {
                        role == "gateway" -> GatewayScreen(vm)
                        !registered || !onboarded -> Onboarding(vm, registered)
                        emergency && !preferNormal -> EmergencyScreen(vm) { preferNormal = true; openAnyway = false }
                        else -> NormalMode(vm, if (declared) state.emergency?.name else null, outside = declared && !inside) {
                            preferNormal = false; openAnyway = true
                        }
                    }
                }
            }
        }
    }

    override fun onStart() {
        super.onStart()
        if (vm.repo.prefs.role == "gateway") return              // the gateway phone has no citizen data to load
        vm.updateHere(this)
        if (vm.repo.prefs.token != null) { vm.refreshAll(); vm.startLive() }
    }

    override fun onStop() {
        vm.stopLive()
        super.onStop()
    }
}

@Composable
private fun NormalMode(vm: MainViewModel, emergencyName: String?, outside: Boolean, onEmergency: () -> Unit) {
    val emergency = emergencyName != null
    var tab by rememberSaveable { mutableStateOf("home") }
    val snackbar = androidx.compose.runtime.remember { androidx.compose.material3.SnackbarHostState() }
    EventSnackbars(vm, snackbar)
    var settings by rememberSaveable { mutableStateOf(false) }
    BackHandler(settings || tab != "home") { if (settings) settings = false else tab = "home" }
    Column(Modifier.fillMaxSize()) {
        // Top bar
        Row(Modifier.fillMaxWidth().background(P.surface).padding(start = 12.dp, end = 4.dp, top = 6.dp, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically) {
            if (settings) IconButton(onClick = { settings = false }) { Icon(Icons.AutoMirrored.Outlined.ArrowBack, "Back", tint = P.ink) }
            else IconBadge(Icons.Outlined.Shield, P.blue, P.blueSoft, 34.dp)
            Text(if (settings) "Settings" else when (tab) { "map" -> "Map"; "prepare" -> "Prepare"; "family" -> "Family"; else -> "Suraksha Setu" },
                style = MaterialTheme.typography.titleLarge, color = P.ink, modifier = Modifier.weight(1f).padding(start = 10.dp))
            if (!settings) {
                IconButton(onClick = { vm.refreshAll(quiet = false) }, enabled = !vm.busy) {
                    if (vm.busy) androidx.compose.material3.CircularProgressIndicator(Modifier.padding(12.dp).fillMaxSize(), strokeWidth = 2.dp, color = P.blue)
                    else Icon(Icons.Outlined.Refresh, androidx.compose.ui.res.stringResource(org.surakshasetu.app.R.string.refresh), tint = P.muted)
                }
                IconButton(onClick = { settings = true }) { Icon(Icons.Outlined.Settings, "Settings", tint = P.muted) }
            }
        }
        // The ONE emergency surface in normal mode (every tab): the whole banner opens emergency mode.
        if (emergency && !settings) {
            Row(Modifier.fillMaxWidth().background(if (outside) P.amber else P.red).clickable(onClick = onEmergency).padding(horizontal = 16.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.Campaign, null, tint = androidx.compose.ui.graphics.Color.White, modifier = Modifier.padding(end = 10.dp))
                Text(androidx.compose.ui.res.stringResource(if (outside) org.surakshasetu.app.R.string.banner_emergency_outside
                    else org.surakshasetu.app.R.string.banner_emergency, emergencyName ?: ""),
                    color = androidx.compose.ui.graphics.Color.White, style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                Icon(Icons.AutoMirrored.Outlined.ArrowForward, null, tint = androidx.compose.ui.graphics.Color.White)
            }
        }
        Box(Modifier.weight(1f).background(P.bg)) {
            if (settings) SettingsScreen(vm) { settings = false }
            else when (tab) {
                "map" -> MapScreen(vm)
                "prepare" -> PrepareScreen(vm)
                "family" -> FamilyScreen(vm)
                else -> HomeScreen(vm, inArea = emergency && !outside, onOpenPrepare = { tab = "prepare" }, onOpenFamily = { tab = "family" }, onOpenEmergency = onEmergency,
                    onShowShelter = { vm.mapShelter = it; tab = "map" })
            }
            androidx.compose.material3.SnackbarHost(snackbar, Modifier.align(Alignment.BottomCenter).padding(12.dp))
        }
        if (!settings) NavigationBar(containerColor = P.surface, tonalElevation = 0.dp) {
            listOf(Triple("home", "Home", Icons.Outlined.Home), Triple("map", "Map", Icons.Outlined.Map),
                Triple("prepare", "Prepare", Icons.Outlined.Checklist), Triple("family", "Family", Icons.Outlined.Groups)).forEach { (k, l, ic) ->
                NavigationBarItem(selected = tab == k, onClick = { tab = k }, icon = { Icon(ic, l) }, label = { Text(l) },
                    colors = NavigationBarItemDefaults.colors(selectedIconColor = P.blue, selectedTextColor = P.blue,
                        indicatorColor = P.blueSoft, unselectedIconColor = P.muted, unselectedTextColor = P.muted))
            }
        }
    }
}
