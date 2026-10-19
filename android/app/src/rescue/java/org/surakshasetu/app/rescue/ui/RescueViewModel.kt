package org.surakshasetu.app.rescue.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.surakshasetu.app.rescue.RescueApp
import org.surakshasetu.app.rescue.data.TeamLogic
import org.surakshasetu.app.rescue.data.TeamRepo
import org.surakshasetu.app.rescue.data.TeamRoute

/** Screen glue: the repo's flows, the live long-poll while the app is open, and one-off messages (snackbars). */
class RescueViewModel(app: Application) : AndroidViewModel(app) {
    val repo: TeamRepo = (app as RescueApp).repo
    val state = repo.state
    val items = repo.items
    val link = repo.link
    val here = repo.here
    val signedIn = repo.signedIn
    val dropOffs = repo.dropOffs
    val signOutReason = repo.signOutReason

    /** A one-off result ("Sent", "Queued: goes out when there is network"). */
    data class Event(val text: String, val error: Boolean = false)
    private val _events = MutableSharedFlow<Event>(extraBufferCapacity = 8)
    val events: SharedFlow<Event> = _events.asSharedFlow()

    private val _routes = MutableStateFlow<Map<String, TeamRoute>>(emptyMap())
    /** Routes by "taskId:profile". */
    val routes: StateFlow<Map<String, TeamRoute>> = _routes.asStateFlow()

    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy.asStateFlow()

    private var poller: Job? = null

    init {
        // The server refused an action / message ("wait for a reply: 6 min left"): always tell the team.
        viewModelScope.launch { repo.notices.collect { _events.tryEmit(Event(it, error = true)) } }
    }

    /** While the app is in the foreground: one long-poll always open (backoff 2 -> 60 s when offline). */
    fun startLive() {
        if (poller?.isActive == true) return
        poller = viewModelScope.launch {
            var backoff = 2_000L
            repo.flush()
            while (isActive) {
                if (!repo.signedIn.value) { delay(1_000); continue }
                val ok = repo.longPoll(25)
                if (ok) {
                    backoff = 2_000L
                    if (repo.outbox.size() > 0) repo.flush()        // data is back: queued actions go now
                } else {
                    delay(backoff); backoff = (backoff * 2).coerceAtMost(60_000L)
                    repo.flush()                                    // maybe SMS can carry it meanwhile
                }
            }
        }
    }

    fun stopLive() { poller?.cancel(); poller = null }

    fun login(server: String, code: String, name: String, phone: String, done: (String?) -> Unit) {
        viewModelScope.launch {
            _busy.value = true
            val err = repo.login(server, code, name, phone)
            _busy.value = false
            if (err == null) { repo.fetchDropOffs(); RescueApp.instance.ensureService(); startLive() }
            done(err)
        }
    }

    fun signOut(dropQueue: Boolean) { stopLive(); repo.signOut(dropQueue); RescueApp.instance.onStateChanged(repo.state.value) }

    fun refresh() = viewModelScope.launch {
        _busy.value = true
        val ok = repo.sync(); repo.flush(); repo.fetchDropOffs()
        _busy.value = false
        if (!ok) _events.tryEmit(Event("No connection to the command center. Showing the last saved tasks."))
    }

    /** A team action. [label] names it in the result message. */
    fun act(action: Int, task: Long = 0, count: Int = 0, place: Long = 0, reason: Int = 0, note: String = "") {
        viewModelScope.launch {
            val via = repo.act(action, task, count, place, reason, note)
            report(TeamLogic.actionLabel(action), via)
            RescueApp.instance.ensureService()
        }
    }

    fun send(task: Long, text: String) {
        viewModelScope.launch { report("Message", repo.message(task, text)) }
    }

    fun resend(itemId: Long) = viewModelScope.launch { report("Sent again", repo.resend(itemId)) }

    private fun report(what: String, via: String) {
        val text = when (via) {
            "data" -> "$what: sent"
            "sms" -> "$what: sent by SMS, waiting for the receipt"
            "nothing" -> return
            else -> if (repo.prefs.gatewayNumbers.isEmpty()) "$what: queued. No network and no SMS gateway number (Team tab)."
                else "$what: queued, goes out as soon as there is network or SMS"
        }
        _events.tryEmit(Event(text, error = via == "queued"))
    }

    fun loadRoute(taskId: Long, profile: String) {
        viewModelScope.launch {
            val r = repo.route(taskId, profile) ?: return@launch
            _routes.value = _routes.value + ("$taskId:$profile" to r)
        }
    }

    fun loadDropOffs() = viewModelScope.launch { repo.fetchDropOffs() }

    fun saveSettings(server: String, gateway: String) {
        repo.prefs.serverUrl = server
        repo.prefs.gatewayNumber = gateway
        repo.prefs.gatewayIndex = 0
        _events.tryEmit(Event("Settings saved"))
        viewModelScope.launch { repo.flush() }
    }

    fun toast(text: String) { _events.tryEmit(Event(text)) }
}
