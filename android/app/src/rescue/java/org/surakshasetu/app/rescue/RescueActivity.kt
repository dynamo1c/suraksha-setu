package org.surakshasetu.app.rescue

import android.Manifest
import android.content.Intent
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Assignment
import androidx.compose.material.icons.automirrored.outlined.Chat
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.flow.MutableStateFlow
import org.surakshasetu.app.rescue.ui.LinkStrip
import org.surakshasetu.app.rescue.ui.MessagesScreen
import org.surakshasetu.app.rescue.ui.RescueViewModel
import org.surakshasetu.app.rescue.ui.SignInScreen
import org.surakshasetu.app.rescue.ui.TaskScreen
import org.surakshasetu.app.rescue.ui.TasksScreen
import org.surakshasetu.app.rescue.ui.TeamScreen
import org.surakshasetu.app.rescue.ui.ThreadScreen
import org.surakshasetu.app.rescue.ui.dutyColor
import org.surakshasetu.app.rescue.ui.dutyLabel
import org.surakshasetu.app.ui.theme.P
import org.surakshasetu.app.ui.theme.Pill
import org.surakshasetu.app.ui.theme.SurakshaTheme

/**
 * The rescue team app. Not signed in -> SignInScreen. Signed in -> Tasks · Messages · Team, with a task
 * screen and thread screen on top. A notification opens its task. The long-poll runs while visible.
 */
class RescueActivity : ComponentActivity() {
    private val vm: RescueViewModel by viewModels()
    /** Task to open from a notification (0 = none). */
    private val openFromIntent = MutableStateFlow(0L)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        openFromIntent.value = intent.getLongExtra(Notify.EXTRA_TASK, 0)
        setContent {
            SurakshaTheme(dark = false) {
                val signedIn by vm.signedIn.collectAsStateWithLifecycle()
                Box(Modifier.fillMaxSize().background(P.bg).safeDrawingPadding()) {
                    if (!signedIn) SignInScreen(vm) else Main()
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getLongExtra(Notify.EXTRA_TASK, 0).takeIf { it > 0 }?.let { openFromIntent.value = it }
    }

    override fun onStart() { super.onStart(); vm.startLive() }
    override fun onStop() { vm.stopLive(); super.onStop() }

    @Composable
    private fun Main() {
        val state by vm.state.collectAsStateWithLifecycle()
        val link by vm.link.collectAsStateWithLifecycle()
        val busy by vm.busy.collectAsStateWithLifecycle()
        val fromIntent by openFromIntent.collectAsStateWithLifecycle()
        var tab by rememberSaveable { mutableStateOf("tasks") }
        var task by rememberSaveable { mutableLongStateOf(0L) }          // open task screen (0 = none)
        var thread by rememberSaveable { mutableLongStateOf(-1L) }       // open thread (-1 = none, 0 = team channel)
        val snack = remember { SnackbarHostState() }

        LaunchedEffect(fromIntent) { if (fromIntent > 0) { task = fromIntent; thread = -1; openFromIntent.value = 0 } }
        LaunchedEffect(Unit) {
            vm.events.collect { e -> snack.currentSnackbarData?.dismiss(); snack.showSnackbar(e.text, duration = if (e.error) SnackbarDuration.Long else SnackbarDuration.Short) }
        }
        Permissions()
        BackHandler(enabled = thread >= 0 || task > 0) { if (thread >= 0) thread = -1 else task = 0 }

        Box(Modifier.fillMaxSize()) {
            when {
                thread >= 0 -> ThreadScreen(vm, thread, onBack = { thread = -1 })
                task > 0 -> TaskScreen(vm, task, onBack = { task = 0 }, onThread = { thread = task })
                else -> Column(Modifier.fillMaxSize()) {
                    Row(Modifier.fillMaxWidth().background(P.surface).padding(start = 16.dp, end = 4.dp, top = 8.dp, bottom = 8.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(state.team?.name ?: "Suraksha Rescue", style = MaterialTheme.typography.titleLarge, color = P.ink, maxLines = 1)
                            Text(vm.repo.prefs.memberName, color = P.muted, fontSize = 13.sp)
                        }
                        state.team?.let { Pill(dutyLabel(it.status), dutyColor(it.status)) }
                        Spacer(Modifier.width(4.dp))
                        IconButton(onClick = { vm.refresh() }, modifier = Modifier.size(56.dp)) {
                            if (busy) CircularProgressIndicator(Modifier.size(24.dp), strokeWidth = 3.dp)
                            else Icon(Icons.Outlined.Refresh, "Refresh", tint = P.ink2)
                        }
                    }
                    LinkStrip(link)
                    Box(Modifier.weight(1f)) {
                        when (tab) {
                            "tasks" -> TasksScreen(vm) { task = it }
                            "messages" -> MessagesScreen(vm) { thread = it }
                            else -> TeamScreen(vm)
                        }
                    }
                    NavigationBar(containerColor = P.surface) {
                        val colors = NavigationBarItemDefaults.colors(selectedIconColor = P.blue, selectedTextColor = P.blue, indicatorColor = P.blueSoft,
                            unselectedIconColor = P.muted, unselectedTextColor = P.muted)
                        val active = state.activeTasks.size
                        NavigationBarItem(tab == "tasks", { tab = "tasks" }, colors = colors, label = { Text("Tasks", fontWeight = FontWeight.SemiBold) },
                            icon = { BadgedBox(badge = { if (active > 0) Badge(containerColor = P.red) { Text("$active") } }) {
                                Icon(Icons.AutoMirrored.Outlined.Assignment, null) } })
                        NavigationBarItem(tab == "messages", { tab = "messages" }, colors = colors, label = { Text("Messages", fontWeight = FontWeight.SemiBold) },
                            icon = { Icon(Icons.AutoMirrored.Outlined.Chat, null) })
                        NavigationBarItem(tab == "team", { tab = "team" }, colors = colors, label = { Text("Team", fontWeight = FontWeight.SemiBold) },
                            icon = { Icon(Icons.Outlined.Groups, null) })
                    }
                }
            }
            SnackbarHost(snack, Modifier.align(Alignment.BottomCenter).padding(bottom = 88.dp))
        }
    }

    /** Asks once after sign-in for what the team app needs; then starts the location service. */
    @Composable
    private fun Permissions() {
        val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
            RescueApp.instance.ensureService()
        }
        LaunchedEffect(Unit) {
            val want = buildList {
                add(Manifest.permission.ACCESS_FINE_LOCATION); add(Manifest.permission.ACCESS_COARSE_LOCATION)
                if (Build.VERSION.SDK_INT >= 33) add(Manifest.permission.POST_NOTIFICATIONS)
                add(Manifest.permission.SEND_SMS); add(Manifest.permission.RECEIVE_SMS)
                add(Manifest.permission.READ_PHONE_STATE); add(Manifest.permission.READ_PHONE_NUMBERS)
                add(Manifest.permission.CALL_PHONE)
            }.filter { checkSelfPermission(it) != android.content.pm.PackageManager.PERMISSION_GRANTED }
            if (want.isNotEmpty()) launcher.launch(want.toTypedArray()) else RescueApp.instance.ensureService()
        }
    }
}
