package org.surakshasetu.app.rescue

import android.app.Application
import org.maplibre.android.MapLibre
import org.surakshasetu.app.rescue.data.TeamRepo
import org.surakshasetu.app.rescue.data.TeamState

/**
 * The rescue team app's process: one [TeamRepo] for the screens, the location service and the SMS
 * receiver. The location service runs while the team is signed in and on duty (or has something
 * still to send), started / stopped on state changes.
 */
class RescueApp : Application() {
    lateinit var repo: TeamRepo
        private set
    private var serviceWanted = false

    override fun onCreate() {
        super.onCreate()
        instance = this
        MapLibre.getInstance(this)
        Notify.channels(this)
        repo = TeamRepo(this)
        repo.onStateChanged = ::onStateChanged
        onStateChanged(repo.state.value)
    }

    /** Called on every state change: start the location service when it becomes needed, stop it when not. */
    fun onStateChanged(s: TeamState) {
        val want = wantsService(s)
        if (want && !serviceWanted) LocationService.start(this)
        if (!want && serviceWanted) LocationService.stop(this)
        serviceWanted = want
    }

    fun wantsService(s: TeamState = repo.state.value): Boolean =
        repo.signedIn.value && (s.team?.status != "off_duty" || repo.outbox.size() > 0)

    /** The screen calls this once permissions are granted (a start from the foreground is always allowed). */
    fun ensureService() {
        if (wantsService()) { LocationService.start(this); serviceWanted = true }
    }

    companion object {
        lateinit var instance: RescueApp
            private set
        val repo: TeamRepo get() = instance.repo
    }
}
