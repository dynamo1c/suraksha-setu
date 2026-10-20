package org.surakshasetu.app.rescue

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
import org.surakshasetu.app.R
import org.surakshasetu.app.wire.Fix
import java.util.concurrent.Executors
import kotlin.coroutines.resume
import org.surakshasetu.app.data.DemoPlace

/**
 * Foreground service: shares the team's location with the command center while the team is on duty,
 * and keeps the outbox moving (resends, SMS receipts) when the screen is off.
 * Loop: one fix -> outbox -> send (data, else SMS, else keep) -> sync -> sleep the server's `n`
 * (30 s with an active task, 300 s otherwise). The GPS is off between fixes.
 */
class LocationService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private var loop: Job? = null
    private val gpsExecutor = Executors.newSingleThreadExecutor()

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        try {
            ServiceCompat.startForeground(this, Notify.ID_TRACK, notification(),
                if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0)
        } catch (e: Exception) {
            Log.w(TAG, "cannot start foreground location", e)       // no permission yet, or a background start refused
            stopSelf(); return START_NOT_STICKY
        }
        if (loop?.isActive != true) loop = scope.launch { run() }
        return START_STICKY
    }

    private fun notification() = run {
        val s = RescueApp.repo.state.value
        val task = s.activeTasks.firstOrNull()
        NotificationCompat.Builder(this, Notify.CH_TRACK)
            .setSmallIcon(R.drawable.ic_shield)
            .setContentTitle("${s.team?.name ?: "Rescue team"}: sharing location")
            .setContentText(if (task != null) "On task: ${task.label}" else "On duty. The command center sees where the team is.")
            .setOngoing(true)
            .setContentIntent(Notify.openIntent(this, task?.id ?: 0))
            .build()
    }

    private suspend fun run() {
        val app = RescueApp.instance
        val repo = app.repo
        var lastTask: Long? = null
        while (scope.isActive && app.wantsService()) {
            var gotFix = false
            val onDuty = repo.state.value.team?.status != "off_duty"
            val wake = (getSystemService(POWER_SERVICE) as PowerManager)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "suraksha:teamfix").apply { acquire(90_000) }
            try {
                if (onDuty) {
                    val loc = (currentLocation() ?: lastKnown())?.let { DemoPlace.apply(this, it) }
                    if (loc != null && System.currentTimeMillis() - loc.time < 5 * 60_000L) {
                        // Stamped in SERVER time (the replay clock during the Michaung demo).
                        repo.addFix(Fix(repo.serverNowMs() - (System.currentTimeMillis() - loc.time), loc.latitude, loc.longitude))
                        gotFix = true
                    }
                }
                val via = repo.flush()
                if (via == "nothing" || via == "queued") repo.sync()
                Log.i(TAG, "cycle: fix=$gotFix sent=$via next=${repo.prefs.nextPingS}s queued=${repo.outbox.size()}")
            } finally {
                if (wake.isHeld) wake.release()
            }
            val task = repo.state.value.activeTasks.firstOrNull()?.id
            if (task != lastTask) { lastTask = task; runCatching { startForeground(Notify.ID_TRACK, notification()) } }
            val active = repo.state.value.activeTasks.isNotEmpty()
            val n = repo.prefs.nextPingS.takeIf { it > 0 } ?: if (active) 30 else 300
            // No fix (indoors, GPS cold): try again sooner. Something waits for a receipt: look again within 2 min.
            var wait = if (!gotFix && onDuty) minOf(n, 60) else n
            if (repo.outbox.pendingItems().isNotEmpty()) wait = minOf(wait, 60)
            delay(maxOf(15, wait) * 1000L)
        }
        stopSelf()
    }

    /** One fresh fix: fused first (fast, low power), then GPS, then network. */
    private suspend fun currentLocation(): Location? {
        if (!hasPermission(this)) return null
        val lm = getSystemService(LOCATION_SERVICE) as LocationManager
        val order = buildList {
            if (Build.VERSION.SDK_INT >= 31 && lm.allProviders.contains(LocationManager.FUSED_PROVIDER)) add(LocationManager.FUSED_PROVIDER to 10_000L)
            if (lm.isProviderEnabled(LocationManager.GPS_PROVIDER)) add(LocationManager.GPS_PROVIDER to 20_000L)
            if (lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER)) add(LocationManager.NETWORK_PROVIDER to 10_000L)
        }
        for ((provider, timeout) in order) withTimeoutOrNull(timeout) { fixFrom(lm, provider) }?.let { return it }
        return null
    }

    @SuppressLint("MissingPermission")
    private suspend fun fixFrom(lm: LocationManager, provider: String): Location? = suspendCancellableCoroutine { cont ->
        val cancel = CancellationSignal()
        cont.invokeOnCancellation { cancel.cancel() }
        LocationManagerCompat.getCurrentLocation(lm, provider, cancel, gpsExecutor) { loc -> if (cont.isActive) cont.resume(loc) }
    }

    @SuppressLint("MissingPermission")
    private fun lastKnown(): Location? {
        if (!hasPermission(this)) return null
        val lm = getSystemService(LOCATION_SERVICE) as LocationManager
        return lm.getProviders(true).mapNotNull { runCatching { lm.getLastKnownLocation(it) }.getOrNull() }.maxByOrNull { it.time }
    }

    override fun onDestroy() {
        scope.cancel()
        gpsExecutor.shutdown()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "SurakshaTeamLoc"

        fun hasPermission(ctx: Context) =
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED ||
                ContextCompat.checkSelfPermission(ctx, Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED

        fun start(ctx: Context) {
            if (!hasPermission(ctx)) return
            try {
                ContextCompat.startForegroundService(ctx, Intent(ctx, LocationService::class.java))
            } catch (e: Exception) {
                Log.w(TAG, "start refused", e)         // Android 12+: background start without the battery exemption
            }
        }

        fun stop(ctx: Context) { ctx.stopService(Intent(ctx, LocationService::class.java)) }
    }
}
