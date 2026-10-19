package org.surakshasetu.app.gateway

import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import org.surakshasetu.app.App
import org.surakshasetu.app.R
import org.surakshasetu.app.data.Notifier

/**
 * Keeps the SMS gateway relaying with the screen off: forward the inbound queue, then send the
 * server's outbox, every [IDLE_MS] (at once when an SMS arrives, and again soon after a busy round).
 */
class GatewayService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var loop: Job? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP || App.repo.prefs.role != "gateway") { stopSelf(); return START_NOT_STICKY }
        val n = NotificationCompat.Builder(this, Notifier.CH_TRACK)
            .setSmallIcon(R.drawable.ic_shield)
            .setContentTitle("SMS gateway running")
            .setContentText("Relaying citizens' SMS to the command center and its messages back.")
            .setOngoing(true)
            .setContentIntent(Notifier.openAppIntent(this))
            .build()
        try {
            ServiceCompat.startForeground(this, Notifier.ID_GATEWAY, n,
                if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0)
        } catch (e: Exception) {
            Log.w(TAG, "cannot start in the foreground", e)
            stopSelf(); return START_NOT_STICKY
        }
        if (loop?.isActive != true) loop = scope.launch { run() }
        return START_STICKY
    }

    private suspend fun run() {
        GatewayMode.setRunning(true)
        while (scope.isActive) {
            val busy = runCatching { GatewayMode.forwardInbox(this) + GatewayMode.pollOutbox(this) }
                .onFailure { Log.w(TAG, "round failed", it) }.getOrDefault(0)
            // An SMS arriving wakes the loop at once; otherwise poll again after a short pause.
            withTimeoutOrNull(if (busy > 0) 1_000L else IDLE_MS) { GatewayMode.wake.first() }
        }
    }

    override fun onDestroy() {
        GatewayMode.setRunning(false)
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "SurakshaGateway"
        private const val IDLE_MS = 4_000L
        const val ACTION_STOP = "org.surakshasetu.app.GATEWAY_STOP"

        fun start(ctx: Context) {
            runCatching { ContextCompat.startForegroundService(ctx, Intent(ctx, GatewayService::class.java)) }
                .onFailure { Log.w(TAG, "start refused (background start?)", it) }
        }

        fun stop(ctx: Context) {
            ctx.stopService(Intent(ctx, GatewayService::class.java))
            GatewayMode.setRunning(false)
        }
    }
}
