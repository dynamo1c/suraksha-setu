package org.surakshasetu.app.tracking

import android.Manifest
import android.annotation.SuppressLint
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationManager
import android.os.Build
import android.os.CancellationSignal
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import androidx.core.location.LocationManagerCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import org.surakshasetu.app.App
import org.surakshasetu.app.R
import org.surakshasetu.app.data.Notifier
import org.surakshasetu.app.data.Repo
import org.surakshasetu.app.wire.Fix
import java.util.concurrent.Executors
import kotlin.coroutines.resume
import org.surakshasetu.app.data.DemoPlace

/**
 * Foreground service that shares location ONLY while the server says tracking is on ("tr": true,
 * a declared emergency). Loop: take one fix -> queue it -> send (data, else SMS, else keep) ->
 * sleep for the server's `n` seconds (120 s when someone needs rescue ... 1800 s once in a shelter,
 * longer on a low battery). The GPS is off between fixes, which saves the battery.
 */
class TrackingService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private var loop: Job? = null
    private val gpsExecutor = Executors.newSingleThreadExecutor()

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) { stopSelf(); return START_NOT_STICKY }
        val em = App.repo.state.value.emergency?.name ?: "emergency"
        val n = NotificationCompat.Builder(this, Notifier.CH_TRACK)
            .setSmallIcon(R.drawable.ic_shield)
            .setContentTitle("Sharing location: $em")
            .setContentText("Only during this emergency, so rescue teams can find you.")
            .setOngoing(true)
            .setContentIntent(Notifier.openAppIntent(this))
            .build()
        try {
            ServiceCompat.startForeground(this, Notifier.ID_TRACK, n,
                if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0)
        } catch (e: Exception) {
            // No location permission yet (or started from the background without the exemption).
            Log.w(TAG, "cannot start foreground location", e)
            stopSelf(); return START_NOT_STICKY
        }
        if (loop?.isActive != true) loop = scope.launch { run() }
        return START_STICKY
    }

    private suspend fun run() {
        val repo = App.repo
        while (scope.isActive) {
            if (!repo.state.value.tracking) break
            var gotFix = false
            var outside = false
            val wake = (getSystemService(POWER_SERVICE) as PowerManager)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "suraksha:fix").apply { acquire(60_000) }
            try {
                val loc = (currentLocation() ?: lastKnown())?.let { DemoPlace.apply(this, it) }
                if (loc != null && System.currentTimeMillis() - loc.time < 10 * 60_000L) {
                    repo.setHere(loc.latitude, loc.longitude)
                    outside = !repo.inArea(repo.state.value, loc.latitude to loc.longitude)
                    // Outside the emergency area: the fix stays on the phone (it only decides that we are outside).
                    // Stamped in server time (the replay clock during the Michaung demo).
                    if (!outside) repo.addFix(Fix(repo.serverNowMs() - (System.currentTimeMillis() - loc.time), loc.latitude, loc.longitude))
                    if (!outside) checkReached(repo, loc)
                    gotFix = true
                }
                val via = repo.flush()
                Log.i(TAG, "cycle: fix=${gotFix} sent=$via next=${repo.prefs.nextPingS}s queued=${repo.queue.size()}")
                if (via == "nothing" || via == "queued") repo.sync()     // nothing to send: still look for changes
            } finally {
                if (wake.isHeld) wake.release()
            }
            val n = repo.prefs.nextPingS
            if (n == 0 && !repo.state.value.tracking) break          // the server says: no emergency, stop
            // No fix (indoors, GPS cold): try again sooner than the normal interval.
            // Outside the area: just look again now and then, in case the person travels into it.
            val wait = if (outside) maxOf(n, OUTSIDE_CHECK_S) else if (n == 0) 300 else if (!gotFix) minOf(n, 120) else n
            delay(maxOf(60, wait) * 1000L)
        }
        stopSelf()
    }

    /** Within 150 m of the assigned shelter and not confirmed yet: ask "Have you reached?". */
    private fun checkReached(repo: Repo, loc: Location) {
        val sh = repo.state.value.shelter ?: return
        if (repo.prefs.reachedShelter == sh.id) return
        if (Repo.distanceM(loc.latitude, loc.longitude, sh.lat, sh.lon) <= REACHED_M) Notifier.reached(this, sh.name)
    }

    /** One fresh fix: the fused provider first (fast, low power), then raw GPS (phones without Google services, emulator). */
    private suspend fun currentLocation(): Location? {
        if (!hasPermission()) return null
        val lm = getSystemService(LOCATION_SERVICE) as LocationManager
        val order = buildList {
            if (Build.VERSION.SDK_INT >= 31 && lm.allProviders.contains(LocationManager.FUSED_PROVIDER)) add(LocationManager.FUSED_PROVIDER to 10_000L)
            if (lm.isProviderEnabled(LocationManager.GPS_PROVIDER)) add(LocationManager.GPS_PROVIDER to 25_000L)
            if (lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER)) add(LocationManager.NETWORK_PROVIDER to 10_000L)
        }
        for ((provider, timeout) in order) {
            withTimeoutOrNull(timeout) { fixFrom(lm, provider) }?.let { return it }
        }
        return null
    }

    @SuppressLint("MissingPermission")
    private suspend fun fixFrom(lm: LocationManager, provider: String): Location? = suspendCancellableCoroutine { cont ->
        val cancel = CancellationSignal()
        cont.invokeOnCancellation { cancel.cancel() }
        LocationManagerCompat.getCurrentLocation(lm, provider, cancel, gpsExecutor) { loc ->
            if (cont.isActive) cont.resume(loc)
        }
    }

    @SuppressLint("MissingPermission")
    private fun lastKnown(): Location? {
        if (!hasPermission()) return null
        val lm = getSystemService(LOCATION_SERVICE) as LocationManager
        return lm.getProviders(true).mapNotNull { runCatching { lm.getLastKnownLocation(it) }.getOrNull() }.maxByOrNull { it.time }
    }

    private fun hasPermission() =
        ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED ||
            ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED

    override fun onDestroy() {
        scope.cancel()
        gpsExecutor.shutdown()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "SurakshaTracking"
        private const val OUTSIDE_CHECK_S = 900
        private const val ACTION_STOP = "stop"
        const val REACHED_M = 150.0

        fun start(ctx: Context) {
            val hasLoc = ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED ||
                ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED
            if (!hasLoc) return            // the app asks for it on screen; without it there is nothing to share
            try {
                ContextCompat.startForegroundService(ctx, Intent(ctx, TrackingService::class.java))
            } catch (e: Exception) {
                // Android 12+ may refuse a start from the background unless the battery exemption is on.
                Log.w(TAG, "start refused", e)
            }
        }

        fun stop(ctx: Context) {
            ctx.stopService(Intent(ctx, TrackingService::class.java))
        }
    }
}
