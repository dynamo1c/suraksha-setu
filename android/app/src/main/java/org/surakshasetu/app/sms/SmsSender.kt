package org.surakshasetu.app.sms

import android.Manifest
import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.Build
import android.telephony.SmsManager
import android.telephony.SubscriptionManager
import android.util.Log
import androidx.core.content.ContextCompat
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.atomic.AtomicInteger
import kotlin.coroutines.resume

/**
 * Sends SMS silently (no SMS app opens; needs SEND_SMS) and WAITS for the phone network's answer
 * for every part, so a text that never left (no balance, no signal, airplane mode) is reported
 * instead of being lost. Used by the citizen app's SMS fallback and by the gateway phone.
 */
object SmsSender {
    private const val TAG = "SurakshaSms"
    private val codes = AtomicInteger(5000)

    fun canSend(ctx: Context): Boolean =
        ContextCompat.checkSelfPermission(ctx, Manifest.permission.SEND_SMS) == PackageManager.PERMISSION_GRANTED &&
            // FEATURE_TELEPHONY_MESSAGING exists only from Android 13; older phones declare plain telephony.
            ctx.packageManager.hasSystemFeature(
                if (Build.VERSION.SDK_INT >= 33) PackageManager.FEATURE_TELEPHONY_MESSAGING else PackageManager.FEATURE_TELEPHONY,
            )

    /**
     * Sends the texts in order. "" = all sent; otherwise the error. On a dual-SIM phone the SIM with
     * [preferNumber] goes first (the server knows the person by that number), then the default SMS
     * SIM, then any other: one SIM without SMS balance does not stop a help request.
     */
    suspend fun sendAll(ctx: Context, to: String, texts: List<String>, preferNumber: String? = null): String {
        var last = "no SIM can send SMS"
        for (sub in sims(ctx, preferNumber)) {
            var err = ""
            for (t in texts) {
                err = send(ctx, to, t, sub) ?: "no answer from the phone network"
                if (err.isNotEmpty()) break
            }
            if (err.isEmpty()) return ""
            last = err
        }
        return last
    }

    /** Subscription ids to try, best first (null = the system default, when the SIM list is not readable). */
    @Suppress("DEPRECATION")
    private fun sims(ctx: Context, preferNumber: String?): List<Int?> {
        val default = SubscriptionManager.getDefaultSmsSubscriptionId().takeIf { it != SubscriptionManager.INVALID_SUBSCRIPTION_ID }
        val sm = ctx.getSystemService(SubscriptionManager::class.java)
        val active = try { sm?.activeSubscriptionInfoList?.map { it.subscriptionId } ?: emptyList() } catch (e: SecurityException) { emptyList() }
        if (active.isEmpty()) return listOf(default)
        val canRead = listOf(Manifest.permission.READ_PHONE_NUMBERS, Manifest.permission.READ_PHONE_STATE)
            .all { ContextCompat.checkSelfPermission(ctx, it) == PackageManager.PERMISSION_GRANTED }
        val mine = preferNumber?.takeIf { canRead }?.let { want ->
            active.firstOrNull { id ->
                val n = try { if (Build.VERSION.SDK_INT >= 33) sm.getPhoneNumber(id) else sm.getActiveSubscriptionInfo(id)?.number } catch (e: Exception) { null }
                n != null && samePhone(n, want)
            }
        }
        return listOfNotNull(mine, default).plus(active).distinct()
    }

    /**
     * One text (split if it is longer than one SMS). "" = the network took every part, else the
     * error; null = no answer within a minute.
     */
    suspend fun send(ctx: Context, to: String, text: String, subId: Int? = null): String? = withTimeoutOrNull(60_000) {
        suspendCancellableCoroutine { cont ->
            val (mgr, sub) = manager(ctx, subId)
            val parts = mgr.divideMessage(text)
            val action = "org.surakshasetu.app.SMS_SENT." + codes.incrementAndGet()
            var left = parts.size
            var error: String? = null
            val rx = object : BroadcastReceiver() {
                override fun onReceive(c: Context, i: Intent) {
                    if (resultCode != Activity.RESULT_OK) error = errorName(resultCode)
                    if (--left == 0) {
                        runCatching { ctx.unregisterReceiver(this) }
                        Log.i(TAG, "SMS to ${to.takeLast(4)} via SIM sub $sub: ${error ?: "sent"} (${text.length} chars, ${parts.size} part(s))")
                        if (cont.isActive) cont.resume(error ?: "")
                    }
                }
            }
            ContextCompat.registerReceiver(ctx, rx, IntentFilter(action), ContextCompat.RECEIVER_NOT_EXPORTED)
            cont.invokeOnCancellation { runCatching { ctx.unregisterReceiver(rx) } }
            val sent = ArrayList(parts.map {
                PendingIntent.getBroadcast(ctx, codes.incrementAndGet(), Intent(action).setPackage(ctx.packageName), PendingIntent.FLAG_IMMUTABLE)
            })
            try {
                if (parts.size == 1) mgr.sendTextMessage(to, null, text, sent[0], null)
                else mgr.sendMultipartTextMessage(to, null, parts, sent, null)
            } catch (e: Exception) {
                runCatching { ctx.unregisterReceiver(rx) }
                Log.w(TAG, "SMS to ${to.takeLast(4)} refused", e)
                if (cont.isActive) cont.resume("cannot send: ${e.message?.take(40)}")
            }
        }
    }

    private fun errorName(code: Int) = when (code) {
        SmsManager.RESULT_ERROR_NO_SERVICE -> "no signal"
        SmsManager.RESULT_ERROR_RADIO_OFF -> "airplane mode"
        SmsManager.RESULT_ERROR_NULL_PDU -> "bad message"
        SmsManager.RESULT_ERROR_GENERIC_FAILURE -> "network refused it (SMS balance / SIM?)"
        5 -> "SMS limit reached on this phone"
        6 -> "blocked by fixed dialling numbers"
        10, 17 -> "operator refused it (SMS pack / balance on this SIM?)"
        else -> "error $code"
    }

    /**
     * The SIM that sends: the phone's default SMS SIM, else its default SIM. On a dual-SIM phone set
     * to "ask every time" there is no default, and the plain SmsManager can fail silently.
     */
    @Suppress("DEPRECATION")
    private fun manager(ctx: Context, subId: Int? = null): Pair<SmsManager, Int> {
        var sub = subId ?: SubscriptionManager.getDefaultSmsSubscriptionId()
        if (sub == SubscriptionManager.INVALID_SUBSCRIPTION_ID) sub = SubscriptionManager.getDefaultSubscriptionId()
        val base = if (Build.VERSION.SDK_INT >= 31) ctx.getSystemService(SmsManager::class.java) else SmsManager.getDefault()
        if (sub == SubscriptionManager.INVALID_SUBSCRIPTION_ID) return base to sub
        return (if (Build.VERSION.SDK_INT >= 31) base.createForSubscriptionId(sub) else SmsManager.getSmsManagerForSubscriptionId(sub)) to sub
    }

    /** "+91 98765 43210" and "09876543210" are the same phone: compare the last 10 digits. */
    fun samePhone(a: String, b: String): Boolean {
        val da = a.filter { it.isDigit() }.takeLast(10)
        val db = b.filter { it.isDigit() }.takeLast(10)
        return da.length == 10 && da == db
    }
}
