package org.surakshasetu.app.sms

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony
import org.surakshasetu.app.App
import org.surakshasetu.app.gateway.GatewayMode
import org.surakshasetu.app.wire.Wire

/**
 * Incoming SMS (needs RECEIVE_SMS; the app does NOT have to be the default SMS app).
 *  Citizen mode: texts from the gateway number only. "S2E ..." = emergency declared (switch to emergency
 *                mode with no data), "S2R ..." = route update (redraw the route),
 *                "S2T ..." = my rescue's status, "S2M ..." = a message in my rescue's thread,
 *                anything else = a plain message from the command center (shown as a notification).
 *  Gateway mode: every text goes to GatewayMode (queued, forwarded to the server, reply sent back).
 */
class SmsReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
        val parts = Telephony.Sms.Intents.getMessagesFromIntent(intent) ?: return
        // A long text arrives in parts: join them per sender.
        val bySender = parts.groupBy { it.originatingAddress ?: "" }
            .mapValues { (_, ps) -> ps.joinToString("") { it.messageBody ?: "" } }
        val repo = App.repo
        for ((from, body) in bySender) {
            if (repo.prefs.role == "gateway") { GatewayMode.onSms(ctx, from, body); continue }
            if (repo.prefs.gatewayNumbers.none { SmsSender.samePhone(from, it) }) continue
            val t = body.trim()
            when {
                t.startsWith(Wire.SMS_ACK_PREFIX) -> repo.onAckSms(t)               // our help / safe text arrived
                t.startsWith(Wire.SMS_EMERGENCY_PREFIX) -> repo.onEmergencySms(t)   // emergency declared: switch now
                t.startsWith(Wire.SMS_END_PREFIX) -> repo.onEmergencyEndSms(t)      // emergency over: back to normal mode
                t.startsWith(Wire.SMS_DOWN_PREFIX) -> repo.onRouteSms(t)            // route changed
                t.startsWith(Wire.SMS_TASK_PREFIX) -> repo.onTaskSms(t)             // my rescue: team assigned, have you been rescued? ...
                t.startsWith(Wire.SMS_MSG_PREFIX) -> repo.onMsgSms(t)               // a message from my rescue team / command center
                t.isNotBlank() -> repo.onGatewayText(t)
            }
        }
    }
}
