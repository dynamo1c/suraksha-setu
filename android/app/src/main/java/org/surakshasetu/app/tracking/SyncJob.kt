package org.surakshasetu.app.tracking

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import kotlinx.coroutines.launch
import org.surakshasetu.app.App

/**
 * Every ~15 min (Android's minimum), even with the app closed: sync the state (one 304 when nothing
 * changed) and send anything still queued. This is how a phone learns that an emergency was declared.
 * Plain JobScheduler (part of Android) instead of WorkManager: one library less in the APK.
 */
class SyncJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        val app = App.instance
        app.scope.launch {
            val repo = app.repo
            repo.sync()
            if (!repo.queue.isEmpty()) repo.flush()
            if (repo.state.value.tracking && repo.prefs.role == "citizen") TrackingService.start(app)
            jobFinished(params, false)
        }
        return true                   // work continues on the coroutine
    }

    override fun onStopJob(params: JobParameters) = true

    companion object {
        private const val JOB_ID = 42

        fun schedule(ctx: Context) {
            val js = ctx.getSystemService(JobScheduler::class.java)
            if (js.getPendingJob(JOB_ID) != null) return
            js.schedule(JobInfo.Builder(JOB_ID, ComponentName(ctx, SyncJob::class.java))
                .setPeriodic(15 * 60_000L)
                .setPersisted(true)                       // survives a reboot (RECEIVE_BOOT_COMPLETED)
                .build())
        }
    }
}
