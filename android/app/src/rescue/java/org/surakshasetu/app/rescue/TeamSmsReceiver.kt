package org.surakshasetu.app.rescue

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony

/**
 * Incoming SMS (RECEIVE_SMS; not the default SMS app). Only texts from the gateway number(s) count:
 * "S2K" new assignment, "S2M" message, "S2A" receipt for our SMS packet, anything else = a plain
 * alert from the command center. A long text arrives in parts: joined per sender first.
 */
class TeamSmsReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
        val parts = Telephony.Sms.Intents.getMessagesFromIntent(intent) ?: return
        val repo = RescueApp.repo
        if (!repo.signedIn.value && repo.prefs.memberName.isBlank()) return
        val bySender = parts.groupBy { it.originatingAddress ?: "" }.mapValues { (_, ps) -> ps.joinToString("") { it.messageBody ?: "" } }
        var handled = false
        for ((from, body) in bySender) handled = repo.onSms(from, body) || handled
        // Something arrived for the team: let the service send any reply / resend now (it is allowed to start
        // from an SMS broadcast for a few seconds).
        if (handled) RescueApp.instance.ensureService()
    }
}
