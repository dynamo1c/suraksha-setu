package org.surakshasetu.app.rescue

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import org.surakshasetu.app.R
import org.surakshasetu.app.rescue.data.TeamLogic

/** Notification channels + notifications of the team app. Tapping one opens its task. */
object Notify {
    const val CH_TASKS = "rescue_tasks"        // new assignment, citizen replies (loud)
    const val CH_MSGS = "rescue_msgs"          // messages, command center alerts
    const val CH_TRACK = "rescue_tracking"     // the quiet "sharing the team's location" notice
    const val ID_TRACK = 101
    const val EXTRA_TASK = "task_id"

    fun channels(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH_TASKS, "Rescue tasks", NotificationManager.IMPORTANCE_HIGH)
            .apply { description = "New assignments and replies from the people you rescue" })
        nm.createNotificationChannel(NotificationChannel(CH_MSGS, "Messages", NotificationManager.IMPORTANCE_HIGH)
            .apply { description = "Task threads and the command center's alerts" })
        nm.createNotificationChannel(NotificationChannel(CH_TRACK, "Team location", NotificationManager.IMPORTANCE_LOW)
            .apply { description = "Shown while the team's location is shared with the command center" })
    }

    fun openIntent(ctx: Context, taskId: Long = 0): PendingIntent = PendingIntent.getActivity(
        ctx, taskId.toInt(), Intent(ctx, RescueActivity::class.java).putExtra(EXTRA_TASK, taskId)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    fun event(ctx: Context, e: TeamLogic.Event) {
        val loud = e.kind == "task" || e.kind == "reply_bad" || e.kind == "alert"
        show(ctx, (e.key.hashCode() and 0x7FFFFFFF), if (e.kind.startsWith("task") || e.kind.startsWith("reply")) CH_TASKS else CH_MSGS,
            e.title, e.text, e.taskId, loud)
    }

    fun text(ctx: Context, title: String, text: String, taskId: Long = 0) =
        show(ctx, (title + text).hashCode() and 0x7FFFFFFF, CH_MSGS, title, text, taskId, true)

    private fun show(ctx: Context, id: Int, channel: String, title: String, text: String, taskId: Long, loud: Boolean) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
        val n = NotificationCompat.Builder(ctx, channel)
            .setSmallIcon(R.drawable.ic_shield)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setPriority(if (loud) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
            .setCategory(if (loud) NotificationCompat.CATEGORY_ALARM else NotificationCompat.CATEGORY_MESSAGE)
            .setContentIntent(openIntent(ctx, taskId))
            .setAutoCancel(true)
            .build()
        NotificationManagerCompat.from(ctx).notify(id, n)
    }
}
