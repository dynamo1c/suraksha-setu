package org.surakshasetu.app.ui

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.location.LocationManager
import androidx.annotation.StringRes
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.surakshasetu.app.App
import org.surakshasetu.app.R
import org.surakshasetu.app.data.Replies
import org.surakshasetu.app.data.Repo
import org.surakshasetu.app.map.OfflineMaps
import org.surakshasetu.app.data.DemoPlace

/**
 * A one-off result for a snackbar ("Report sent"). Shown once: events go through a SharedFlow, so
 * coming back to a screen never shows an old message again. Things that are STATE (link, queued,
 * reroute notice, "help sent") are UI elements, not events.
 */
data class UiEvent(val text: String, val error: Boolean = false, val retry: (() -> Unit)? = null)

/** Glue between the screens and [Repo]: screens read flows, buttons call these functions. */
class MainViewModel : ViewModel() {
    val repo: Repo = App.repo
    val state = repo.state
    val registered = repo.registered
    val onboarded = repo.onboarded
    val link = repo.link
    val outlook = repo.outlook
    val area = repo.area
    val family = repo.family
    val overview = repo.overview
    val hospitals = repo.hospitals
    val smsRoute = repo.smsRoute
    val shelters = repo.shelters
    val here = repo.here
    val rescue = repo.rescue
    val offline = OfflineMaps.status

    /** Home "Show on map": the Map tab centres on this shelter and opens its card once. */
    var mapShelter by mutableStateOf<Long?>(null)

    private val _events = MutableSharedFlow<UiEvent>(extraBufferCapacity = 8)
    val events: SharedFlow<UiEvent> = _events.asSharedFlow()

    private fun say(text: String, error: Boolean = false, retry: (() -> Unit)? = null) { _events.tryEmit(UiEvent(text, error, retry)) }
    private fun s(@StringRes id: Int, vararg args: Any) = App.instance.getString(id, *args)

    /** Busy = a refresh is running (top-bar spinner). */
    var busy by mutableStateOf(false)
        private set

    /** Inline form error on the registration page (state of that form, cleared when it is fixed). */
    var formError by mutableStateOf<String?>(null)

    /** "Help request sent" stays visible (status chip) until the person presses I'M SAFE. */
    var helpActive by mutableStateOf(repo.prefs.helpActive)
        private set

    init {
        // When the phone's position first becomes known (or moves > ~2 km), reload "my area".
        viewModelScope.launch {
            var last: Pair<Double, Double>? = null
            repo.here.collect { h ->
                if (h == null) return@collect
                val moved = last?.let { Repo.distanceM(it.first, it.second, h.first, h.second) > 2000 } ?: true
                if (moved) { last = h; repo.fetchOutlook(); repo.fetchArea() }
            }
        }
        // A different emergency (a new declaration, or it ended): the repo forgot the old help request.
        viewModelScope.launch {
            var em = repo.state.value.emergency?.id
            repo.state.collect { st -> if (st.emergency?.id != em) { em = st.emergency?.id; helpActive = repo.prefs.helpActive } }
        }
        // My rescue finished (rescued / closed by the team / cancelled): the "help sent" chip goes.
        viewModelScope.launch {
            var prev = repo.rescue.value?.let { it.id to it.status }
            repo.rescue.collect { r ->
                // only when it BECOMES final: an old finished rescue must not hide a new help request
                if (r != null && r.status in Repo.FINAL_SHOWN && prev != (r.id to r.status)) helpActive = false
                prev = r?.let { it.id to it.status }
            }
        }
        // The server refused an answer or message: say why ("too late to cancel: tell the team in a message").
        viewModelScope.launch { repo.refusals.collect { say("Not done: $it", error = true) } }
    }

    // ---------- registration / onboarding ----------

    fun register(f: Repo.RegisterForm, then: () -> Unit) = viewModelScope.launch {
        busy = true
        formError = repo.register(f)
        busy = false
        if (formError == null) { refreshAll(); then() }
    }

    fun finishOnboarding() = repo.finishOnboarding()

    /** citizen | gateway: which app this phone shows (a gateway phone needs no registration). */
    val role = kotlinx.coroutines.flow.MutableStateFlow(repo.prefs.role)
    fun setRole(r: String) { repo.prefs.role = r; role.value = r }

    // ---------- refresh ----------

    private var packAt = 0L

    /** Everything normal mode shows. In emergency mode only the small things (weak network). */
    fun refreshAll(quiet: Boolean = true): Job = viewModelScope.launch {
        busy = true
        val ok = repo.sync()
        repo.fetchFamily()
        repo.fetchOutlook()
        repo.fetchArea()
        if (!repo.state.value.tracking) {
            repo.fetchOverview()
            repo.place()?.let { (la, lo) -> repo.fetchHospitals(la, lo) }
        }
        if (!repo.hasOfflinePack() || System.currentTimeMillis() - packAt > 30 * 60_000L) {
            if (repo.fetchOfflinePack()) packAt = System.currentTimeMillis()
        }
        if (!repo.queue.isEmpty()) repo.flush()
        busy = false
        if (!ok && !quiet) say(s(R.string.msg_offline), error = true) { refreshAll(quiet = false) }
    }

    /** Map tab: area layers, hospitals and the weather grid (any mode). */
    fun loadMap() = viewModelScope.launch {
        repo.fetchArea()
        repo.place()?.let { (la, lo) -> repo.fetchHospitals(la, lo) }
        repo.fetchOverview()
    }

    private var poller: Job? = null

    /**
     * While the app is open: keep one long-poll open, so an emergency declared on the dashboard
     * switches this phone in about a second. Backs off while the network is down.
     */
    fun startLive() {
        if (poller?.isActive == true) return
        poller = viewModelScope.launch {
            var backoff = 2_000L
            while (isActive) {
                val tracking = repo.state.value.tracking
                val v = repo.state.value.v
                val ok = repo.longPoll()
                if (repo.state.value.tracking != tracking) {           // mode changed: reload the layers
                    repo.fetchArea(); repo.fetchFamily(); repo.fetchOutlook()
                } else if (repo.state.value.v != v) {                  // e.g. a reroute: the new road block on the map
                    repo.fetchArea()
                }
                if (ok) backoff = 2_000L else { delay(backoff); backoff = (backoff * 2).coerceAtMost(60_000L) }
            }
        }
    }

    fun stopLive() { poller?.cancel(); poller = null }

    /** Phone position for "my area", used on the phone only (never sent outside a declared emergency). */
    @SuppressLint("MissingPermission")
    fun updateHere(ctx: Context) {
        if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED) return
        val lm = ctx.getSystemService(LocationManager::class.java)
        val loc = lm.getProviders(true).mapNotNull { runCatching { lm.getLastKnownLocation(it) }.getOrNull() }.maxByOrNull { it.time }
        if (loc != null) DemoPlace.apply(ctx, loc.latitude, loc.longitude).let { (la, lo) -> repo.setHere(la, lo) }
    }

    // ---------- family ----------

    fun joinFamily(code: String, done: (Boolean) -> Unit = {}) = viewModelScope.launch {
        busy = true
        val err = repo.joinFamily(code)
        busy = false
        if (err == null) say(s(R.string.msg_joined, code.uppercase())) else say(err, error = true)
        done(err == null)
    }

    fun addMember(name: String, phone: String, age: Int?, relation: String, done: (Boolean) -> Unit) = viewModelScope.launch {
        busy = true
        val err = repo.addMember(name, phone, age, relation)
        busy = false
        if (err == null) say(s(R.string.msg_member_added, name)) else say(err, error = true)
        done(err == null)
    }

    fun removeMember(id: Long) = viewModelScope.launch { repo.removeMember(id) }

    fun settingsSaved() = say(s(R.string.msg_settings_saved))

    // ---------- emergency actions ----------

    private fun via(v: String, data: Int, sms: Int, queued: Int) = s(when (v) { "data" -> data; "sms" -> sms; else -> queued })

    fun help(what: String, people: Int, note: String) = viewModelScope.launch {
        repo.prefs.helpSentAt = System.currentTimeMillis()
        repo.prefs.helpSupersedes = repo.rescue.value?.takeIf { it.status in Repo.FINAL_SHOWN || it.status == "awaiting_confirm" }?.id ?: 0
        val v = repo.help(what, people, note)
        helpActive = true; repo.prefs.helpActive = true
        say(via(v, R.string.msg_help_data, R.string.msg_help_sms, R.string.msg_help_queued), error = v == "queued")
    }

    fun safe() = viewModelScope.launch {
        val v = repo.safe()
        helpActive = false; repo.prefs.helpActive = false
        say(via(v, R.string.msg_safe_data, R.string.msg_safe_sms, R.string.msg_safe_queued))
    }

    fun reached(shelterId: Long) = viewModelScope.launch {
        say(via(repo.reached(shelterId), R.string.msg_reached_data, R.string.msg_reached_sms, R.string.msg_reached_queued))
    }

    // ---------- my rescue ----------

    /** Answer "Have you been rescued?" / "Can you see the team?", or cancel the help request. */
    fun rescueReply(kind: Int, reason: Int = 0, people: Int = 0, note: String = "") = viewModelScope.launch {
        val v = repo.rescueReply(kind, reason, people, note)
        if (kind == Replies.CANCEL || kind == Replies.RESCUED_YES) { helpActive = false; repo.prefs.helpActive = false }
        say(when (v) {
            "data" -> "Answer sent. The team and the command center can see it."
            "sms" -> "Answer sent by SMS. Waiting for the receipt."
            else -> "No network. Your answer is saved and goes out as soon as it can."
        }, error = v == "queued")
    }

    fun rescueMessage(text: String) = viewModelScope.launch {
        val v = repo.rescueMessage(text)
        if (v == "queued") say("No network. The message goes out as soon as it can.", error = true)
        else if (v == "sms") say("Message sent by SMS.")
    }

    // ---------- broadcasts, shelter jobs, privacy ----------

    var broadcastDismissed by mutableStateOf(repo.prefs.broadcastDismissed)
        private set

    fun dismissBroadcast(id: Long) { broadcastDismissed = id; repo.prefs.broadcastDismissed = id }
    fun broadcastSeen(id: Long) = viewModelScope.launch { repo.broadcastSeen(id) }

    fun answerRole(id: Long, accept: Boolean) = viewModelScope.launch {
        val err = repo.answerRole(id, accept)
        say(err ?: if (accept) "Thank you. The desk knows you will help." else "OK, the desk will ask someone else.", error = err != null)
    }

    fun checkout() = viewModelScope.launch {
        val err = repo.checkout()
        say(err ?: "You have left the shelter. Your location is shared again until you are safe.", error = err != null)
    }

    fun shelterRequest(kind: String, text: String) = viewModelScope.launch {
        val err = repo.shelterRequest(kind, text)
        say(err ?: "Sent to the shelter desk.", error = err != null)
    }

    fun deleteMe(done: () -> Unit) = viewModelScope.launch {
        val err = repo.deleteMe()
        if (err != null) say(err, error = true) else done()
    }

    fun report(kind: Int, people: Int, note: String) = viewModelScope.launch {
        say(via(repo.report(kind, people, note), R.string.msg_report_data, R.string.msg_report_sms, R.string.msg_report_queued))
    }
}
