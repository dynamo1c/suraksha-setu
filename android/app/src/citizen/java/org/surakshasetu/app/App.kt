package org.surakshasetu.app

import android.app.Application
import android.os.Handler
import android.os.Looper
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.maplibre.android.MapLibre
import org.surakshasetu.app.data.Notifier
import org.surakshasetu.app.data.Repo
import org.surakshasetu.app.data.SyncState
import org.surakshasetu.app.map.OfflineMaps
import org.surakshasetu.app.tracking.SyncJob
import org.surakshasetu.app.tracking.TrackingService

/**
 * Starts once per process. Holds the single [Repo] and reacts to state changes:
 *  emergency declared -> notification, location sharing on, offline pack + offline map download;
 *  emergency over     -> location sharing off (privacy by design);
 *  new notice         -> notification ("ROUTE CHANGED: ...").
 */
class App : Application() {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    lateinit var repo: Repo
        private set

    override fun onCreate() {
        super.onCreate()
        instance = this
        MapLibre.getInstance(this)
        Notifier.createChannels(this)
        repo = Repo(this)
        repo.onStateChanged = ::onStateChanged
        SyncJob.schedule(this)
        // App restarted during an emergency (phone reboot, process killed): carry on sharing.
        if (repo.state.value.tracking && repo.prefs.role == "citizen") TrackingService.start(this)
        if (repo.prefs.role == "gateway") org.surakshasetu.app.gateway.GatewayService.start(this)
    }

    private fun onStateChanged(old: SyncState, new: SyncState) {
        val p = repo.prefs
        val em = new.emergency
        if (new.tracking && em != null) {
            if (p.notifiedEmergency != em.id) {
                p.notifiedEmergency = em.id
                Notifier.emergency(this, em.name, outside = !repo.inArea(new))
                scope.launch { repo.fetchOfflinePack() }
            }
            if (!old.tracking) TrackingService.start(this)
            // A new shelter (opened after the pack was saved): refresh the offline list while there is data.
            if (new.shelter != null && new.shelter.id != old.shelter?.id && !new.fromSms) scope.launch { repo.fetchOfflinePack() }
            // Offline map around home / shelter / route (main thread: MapLibre's rule).
            Handler(Looper.getMainLooper()).post { OfflineMaps.ensure(this, repo, new) }
        } else if (old.tracking && !new.tracking) {
            TrackingService.stop(this)
        }
        val text = new.notice?.text
        if (text != null && text != p.notifiedNotice && text != old.notice?.text) {
            p.notifiedNotice = text
            Notifier.notice(this, text)
        }
    }

    companion object {
        lateinit var instance: App
            private set
        val repo: Repo get() = instance.repo
    }
}
