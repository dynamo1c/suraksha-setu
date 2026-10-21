package org.surakshasetu.app.rescue.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CloudDone
import androidx.compose.material.icons.outlined.CloudOff
import androidx.compose.material.icons.outlined.Sms
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import org.surakshasetu.app.rescue.data.TeamOutbox
import org.surakshasetu.app.rescue.data.TeamRepo
import org.surakshasetu.app.ui.theme.P
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

// Shared pieces of the team app's screens. Built for gloved, wet hands: 64 dp buttons, bold labels,
// strong colours, no small tap targets for anything that matters.

/** A big full-width action button. [filled] = solid colour (the main next step); else outlined in [color]. */
@Composable
fun BigButton(text: String, color: Color, modifier: Modifier = Modifier, icon: ImageVector? = null, filled: Boolean = true,
              enabled: Boolean = true, sub: String? = null, onClick: () -> Unit) {
    val shape = RoundedCornerShape(16.dp)
    val bg = if (!enabled) P.surface2 else if (filled) color else P.surface
    val fg = if (!enabled) P.faint else if (filled) Color.White else color
    Row(
        modifier.fillMaxWidth().heightIn(min = 64.dp).clip(shape).background(bg)
            .border(2.dp, if (enabled) color else P.line, shape)
            .then(if (enabled) Modifier.clickable(onClick = onClick) else Modifier)
            .padding(horizontal = 18.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) { Icon(icon, null, tint = fg, modifier = Modifier.size(26.dp)); Spacer(Modifier.width(14.dp)) }
        Column(Modifier.weight(1f)) {
            Text(text, color = fg, fontSize = 18.sp, fontWeight = FontWeight.Bold)
            if (sub != null) Text(sub, color = fg.copy(alpha = 0.85f), fontSize = 13.sp)
        }
    }
}

/** Status chip with a colour per task status. */
@Composable
fun StatusChip(status: String, label: String, pending: Boolean = false) {
    val c = statusColor(status)
    Row(Modifier.clip(RoundedCornerShape(50)).background(c.copy(alpha = 0.14f)).padding(horizontal = 10.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text(label + if (pending) " · sending" else "", color = c, fontSize = 13.sp, fontWeight = FontWeight.Bold, maxLines = 1)
    }
}

@Composable
fun statusColor(status: String): Color = when (status) {
    "open" -> P.red
    "assigned" -> P.blue
    "en_route" -> P.blue
    "on_scene" -> P.violet
    "searching" -> P.amber
    "awaiting_confirm" -> P.teal
    "closed" -> P.green
    else -> P.faint
}

/**
 * The link line every screen shows: Online (green) / SMS only (amber) / Offline (grey), what waits,
 * and when the last report left.
 */
@Composable
fun LinkStrip(link: TeamRepo.LinkStatus, modifier: Modifier = Modifier) {
    val (label, color, icon) = when (link.mode) {
        "online" -> Triple("Online", P.green, Icons.Outlined.CloudDone)
        "sms" -> Triple("SMS only", P.amber, Icons.Outlined.Sms)
        "unknown" -> Triple("Connecting", P.muted, Icons.Outlined.CloudDone)
        else -> Triple("Offline", P.muted, Icons.Outlined.CloudOff)
    }
    Row(modifier.fillMaxWidth().background(color.copy(alpha = 0.12f)).padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = color, modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(8.dp))
        Text(label, color = color, fontWeight = FontWeight.Bold, fontSize = 14.sp)
        Spacer(Modifier.width(10.dp))
        val parts = buildList {
            if (link.queuedItems > 0) add("${link.queuedItems} waiting")
            else if (link.queued > 0) add(if (link.queued == 1) "1 fix queued" else "${link.queued} fixes queued")
            if (link.awaitingReceipt) add("SMS receipt pending")
            if (link.lastUpAt > 0) add("sent ${phoneAgo(link.lastUpAt)}${if (link.lastUpVia == "sms") " by SMS" else ""}")
            link.battery?.let { add("$it %") }
        }
        Text(parts.joinToString(" · "), color = P.ink2, fontSize = 13.sp, maxLines = 1, modifier = Modifier.weight(1f))
    }
    if (link.smsError != null) {
        Text("SMS failed: ${link.smsError}", color = P.red, fontSize = 13.sp,
            modifier = Modifier.fillMaxWidth().background(P.redSoft).padding(horizontal = 16.dp, vertical = 4.dp))
    }
}

/** How an item of ours stands: "Queued", "Sent by SMS", "Delivered" ... */
fun itemState(i: TeamOutbox.Item): String = when (i.state) {
    TeamOutbox.QUEUED -> "Queued"
    TeamOutbox.SENDING -> "Sending"
    TeamOutbox.SMS -> "Sent by SMS · waiting for receipt"
    TeamOutbox.DELIVERED -> if (i.via == "sms") "Delivered by SMS" else "Delivered"
    TeamOutbox.UNCONFIRMED -> "No receipt: may not have arrived"
    TeamOutbox.FAILED -> "Refused: ${i.error ?: "error"}"
    TeamOutbox.REFUSED -> "Not done: ${i.error ?: "refused"}"
    TeamOutbox.RESENT -> "Sent again"
    else -> i.state
}

@Composable
fun itemColor(i: TeamOutbox.Item): Color = when (i.state) {
    TeamOutbox.DELIVERED -> P.green
    TeamOutbox.UNCONFIRMED, TeamOutbox.FAILED, TeamOutbox.REFUSED -> P.red
    TeamOutbox.SMS -> P.amber
    else -> P.muted
}

/** A clock that ticks every second (countdowns). */
@Composable
fun rememberTick(periodMs: Long = 1000): Long {
    var t by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(periodMs) { while (true) { delay(periodMs); t = System.currentTimeMillis() } }
    return t
}

/** "4 min ago" between two server-time instants. */
fun ago(atMs: Long, nowMs: Long): String {
    if (atMs <= 0) return "unknown"
    val s = (nowMs - atMs) / 1000
    return when {
        s < 45 -> "just now"
        s < 3600 -> "${(s + 30) / 60} min ago"
        s < 86_400 -> "${s / 3600} h ${(s % 3600) / 60} min ago"
        else -> "${s / 86_400} days ago"
    }
}

/** "4 min ago" for a phone-clock instant. */
fun phoneAgo(ms: Long) = ago(ms, System.currentTimeMillis())

/** Server time as IST clock time, e.g. "17:32" (the command center works in IST). */
fun clockTime(ms: Long): String = if (ms <= 0) "" else SimpleDateFormat("HH:mm", Locale.getDefault()).apply {
    timeZone = TimeZone.getTimeZone("Asia/Kolkata")
}.format(Date(ms))

fun mmss(ms: Long): String {
    val s = (ms / 1000).coerceAtLeast(0)
    return "%d:%02d".format(s / 60, s % 60)
}

fun dist(m: Double): String = if (m < 1000) "${m.toInt()} m" else "%.1f km".format(m / 1000)

/** "12 min", "1 h 35 min", "32 h" (a far-away team should not read "1955 min"). */
fun duration(s: Double): String {
    val m = (s / 60).toInt().coerceAtLeast(1)
    return when { m < 90 -> "$m min"; m < 600 -> "${m / 60} h ${m % 60} min"; else -> "${m / 60} h" }
}

@Composable
fun SectionTitle(text: String, modifier: Modifier = Modifier) =
    Text(text.uppercase(), modifier = modifier.padding(top = 14.dp, bottom = 6.dp), style = MaterialTheme.typography.labelMedium, color = P.muted)

@Composable
fun Banner(title: String, text: String, color: Color, soft: Color, icon: ImageVector) {
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(soft).border(2.dp, color, RoundedCornerShape(16.dp)).padding(14.dp),
        verticalAlignment = Alignment.Top) {
        Icon(icon, null, tint = color, modifier = Modifier.size(28.dp))
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(title, color = color, fontWeight = FontWeight.Bold, fontSize = 18.sp)
            Spacer(Modifier.height(2.dp))
            Text(text, color = P.ink, fontSize = 15.sp)
        }
    }
}

@Composable
fun Centered(text: String) = Text(text, color = P.muted, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth().padding(24.dp))

@Composable
fun Gap(h: Int = 10) = Spacer(Modifier.height(h.dp))
