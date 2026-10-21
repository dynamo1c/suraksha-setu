package org.surakshasetu.app.data

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import org.surakshasetu.app.R
import org.surakshasetu.app.ui.MainActivity

/** Notification channels + the few notifications the app shows. */
object Notifier {
    const val CH_ALERT = "alerts"          // emergency declared, route changed, have you reached
    const val CH_TRACK = "tracking"        // the quiet "sharing location during the emergency" notice
    const val ID_TRACK = 1
    const val ID_GATEWAY = 5
    private const val ID_EMERGENCY = 2
    private const val ID_NOTICE = 3
    private const val ID_REACHED = 4
    private const val ID_RESCUE = 6
    private const val ID_RESCUE_MSG = 7
    private const val ID_EVAC = 8
    private const val ID_BROADCAST = 9
    private const val ID_JOB = 10

    fun createChannels(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH_ALERT, "Emergency alerts", NotificationManager.IMPORTANCE_HIGH)
            .apply { description = "Emergency declared, route changes, shelter arrival" })
        nm.createNotificationChannel(NotificationChannel(CH_TRACK, "Location sharing", NotificationManager.IMPORTANCE_LOW)
            .apply { description = "Shown while your location is shared during a declared emergency" })
    }

    fun openAppIntent(ctx: Context): PendingIntent = PendingIntent.getActivity(
        ctx, 0, Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    fun emergency(ctx: Context, name: String, outside: Boolean = false) =
        if (outside) show(ctx, ID_EMERGENCY, "Emergency declared: $name", "You are outside its area. Open Suraksha Setu if you are travelling there.")
        else show(ctx, ID_EMERGENCY, "EMERGENCY: $name", "Open Suraksha Setu for your shelter and safe route.")

    fun notice(ctx: Context, text: String) = show(ctx, ID_NOTICE, "Route update", text)

    fun emergencyOver(ctx: Context, name: String) =
        show(ctx, ID_EMERGENCY, "Emergency over: $name", "Location sharing has stopped. Follow official advice; call 112 if in danger.")

    fun reached(ctx: Context, shelter: String) =
        show(ctx, ID_REACHED, "Have you reached $shelter?", "Tap to confirm you are inside the shelter.")

    /** My rescue: team assigned / on the way / here, "Have you been rescued?", closed. */
    fun rescue(ctx: Context, title: String, text: String) = show(ctx, ID_RESCUE, title, text)

    fun rescueMessage(ctx: Context, from: String, text: String) = show(ctx, ID_RESCUE_MSG, "Message from $from", text)

    fun evacuation(ctx: Context, title: String, text: String) = show(ctx, ID_EVAC, title, text)

    fun broadcast(ctx: Context, level: String, text: String) =
        show(ctx, ID_BROADCAST, if (level == "urgent") "URGENT from the command center" else "Message from the command center", text)

    fun shelterJob(ctx: Context, label: String) =
        show(ctx, ID_JOB, "Your shelter needs your help", "$label. Open the app to say yes or no.")

    private fun show(ctx: Context, id: Int, title: String, text: String) {
        if (ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED &&
            android.os.Build.VERSION.SDK_INT >= 33) return
        val n = NotificationCompat.Builder(ctx, CH_ALERT)
            .setSmallIcon(R.drawable.ic_shield)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setContentIntent(openAppIntent(ctx))
            .setAutoCancel(true)
            .build()
        NotificationManagerCompat.from(ctx).notify(id, n)
    }
}
