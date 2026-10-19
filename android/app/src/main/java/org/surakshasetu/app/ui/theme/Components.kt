package org.surakshasetu.app.ui.theme

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Call
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import kotlinx.coroutines.launch
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

// ---------- surfaces ----------

/** The basic card: white (dark: navy) surface, 16 dp corners, hairline border, no heavy shadow. */
@Composable
fun AppCard(
    modifier: Modifier = Modifier,
    tint: Color? = null,
    onClick: (() -> Unit)? = null,
    padding: Dp = 16.dp,
    content: @Composable ColumnScope.() -> Unit,
) {
    val shape = RoundedCornerShape(16.dp)
    Column(
        modifier
            .fillMaxWidth()
            .clip(shape)
            .background(tint ?: P.surface)
            .border(1.dp, P.line, shape)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .padding(padding),
        content = content,
    )
}

/** Small uppercase label above a card's content. */
@Composable
fun Eyebrow(text: String, modifier: Modifier = Modifier, color: Color = P.muted) {
    Text(text.uppercase(), modifier = modifier, style = androidx.compose.material3.MaterialTheme.typography.labelMedium, color = color)
}

@Composable
fun SectionHeader(title: String, action: String? = null, onAction: (() -> Unit)? = null) {
    Row(Modifier.fillMaxWidth().padding(top = 8.dp, bottom = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(title, style = androidx.compose.material3.MaterialTheme.typography.titleMedium, color = P.ink, modifier = Modifier.weight(1f))
        if (action != null && onAction != null) {
            Text(action, color = P.blue, style = androidx.compose.material3.MaterialTheme.typography.labelLarge,
                modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable(onClick = onAction).padding(6.dp))
        }
    }
}

/** Coloured pill: "HIGH", "Online", "2 waiting". */
@Composable
fun Pill(text: String, color: Color, soft: Color = color.copy(alpha = 0.14f), modifier: Modifier = Modifier, icon: ImageVector? = null) {
    Row(
        modifier.clip(RoundedCornerShape(50)).background(soft).padding(horizontal = 10.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) { Icon(icon, null, tint = color, modifier = Modifier.size(14.dp)); Spacer(Modifier.width(4.dp)) }
        Text(text, color = color, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
    }
}

@Composable
fun LevelPill(level: String?, label: String? = null) =
    Pill(label ?: (level ?: "–").replace('_', ' '), levelColor(level), levelSoft(level))

@Composable
fun Dot(color: Color, size: Dp = 8.dp) = Box(Modifier.size(size).clip(CircleShape).background(color))

/** Round icon badge used at the start of list rows. */
@Composable
fun IconBadge(icon: ImageVector, color: Color, soft: Color = color.copy(alpha = 0.12f), size: Dp = 40.dp) {
    Box(Modifier.size(size).clip(RoundedCornerShape(12.dp)).background(soft), contentAlignment = Alignment.Center) {
        Icon(icon, null, tint = color, modifier = Modifier.size(size * 0.55f))
    }
}

/** A list row: icon, title + subtitle, optional trailing content. */
@Composable
fun ListRow(
    icon: ImageVector?, iconColor: Color, title: String, subtitle: String? = null,
    onClick: (() -> Unit)? = null, trailing: @Composable (RowScope.() -> Unit)? = null,
) {
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .padding(vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) { IconBadge(icon, iconColor); Spacer(Modifier.width(12.dp)) }
        Column(Modifier.weight(1f)) {
            Text(title, style = androidx.compose.material3.MaterialTheme.typography.titleSmall, color = P.ink, maxLines = 2,
                overflow = TextOverflow.Ellipsis)
            if (subtitle != null) Text(subtitle, style = androidx.compose.material3.MaterialTheme.typography.bodySmall, color = P.muted)
        }
        if (trailing != null) { Spacer(Modifier.width(8.dp)); trailing() }
    }
}

/** Big number with a label under it (weather tiles). */
@Composable
fun StatTile(value: String, unit: String, label: String, modifier: Modifier = Modifier, icon: ImageVector? = null) {
    Column(modifier.clip(RoundedCornerShape(14.dp)).background(P.surface2).padding(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (icon != null) { Icon(icon, null, tint = P.muted, modifier = Modifier.size(15.dp)); Spacer(Modifier.width(5.dp)) }
            Text(label, color = P.muted, fontSize = 12.sp, maxLines = 1)
        }
        Spacer(Modifier.height(4.dp))
        Row(verticalAlignment = Alignment.Bottom) {
            Text(value, color = P.ink, fontSize = 22.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.width(3.dp))
            Text(unit, color = P.muted, fontSize = 13.sp, modifier = Modifier.padding(bottom = 3.dp))
        }
    }
}

/** What a screen shows when there is nothing yet: says why and what to do. */
@Composable
fun EmptyState(icon: ImageVector, title: String, text: String, action: String? = null, onAction: (() -> Unit)? = null) {
    Column(Modifier.fillMaxWidth().padding(vertical = 18.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        IconBadge(icon, P.muted, P.surface2, 52.dp)
        Spacer(Modifier.height(10.dp))
        Text(title, style = androidx.compose.material3.MaterialTheme.typography.titleSmall, color = P.ink, textAlign = TextAlign.Center)
        Text(text, style = androidx.compose.material3.MaterialTheme.typography.bodySmall, color = P.muted, textAlign = TextAlign.Center,
            modifier = Modifier.padding(horizontal = 12.dp))
        if (action != null && onAction != null) {
            Spacer(Modifier.height(8.dp))
            OutlinedButton(onClick = onAction) { Text(action) }
        }
    }
}

// ---------- buttons ----------

@Composable
fun PrimaryButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true,
                  color: Color = P.blue, icon: ImageVector? = null) {
    Button(
        onClick = onClick, enabled = enabled, modifier = modifier.height(52.dp),
        shape = RoundedCornerShape(14.dp),
        colors = ButtonDefaults.buttonColors(containerColor = color, contentColor = Color.White),
        contentPadding = PaddingValues(horizontal = 18.dp),
    ) {
        if (icon != null) { Icon(icon, null, modifier = Modifier.size(20.dp)); Spacer(Modifier.width(8.dp)) }
        Text(text, style = androidx.compose.material3.MaterialTheme.typography.labelLarge)
    }
}

@Composable
fun SecondaryButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true,
                    icon: ImageVector? = null) {
    OutlinedButton(
        onClick = onClick, enabled = enabled, modifier = modifier.height(48.dp), shape = RoundedCornerShape(14.dp),
        border = BorderStroke(1.dp, P.line), colors = ButtonDefaults.outlinedButtonColors(contentColor = P.ink),
    ) {
        if (icon != null) { Icon(icon, null, modifier = Modifier.size(18.dp)); Spacer(Modifier.width(8.dp)) }
        Text(text, style = androidx.compose.material3.MaterialTheme.typography.labelLarge)
    }
}

/**
 * Hold to send: the action fires only after the finger stays down for [holdMs] (no accidental SOS).
 * A bar fills while holding.
 */
@Composable
fun HoldButton(text: String, color: Color, modifier: Modifier = Modifier, holdMs: Int = 1200, onDone: () -> Unit) {
    val progress = remember { Animatable(0f) }
    val scope = rememberCoroutineScope()
    Box(
        modifier.height(64.dp).clip(RoundedCornerShape(16.dp)).background(color.copy(alpha = 0.35f))
            .pointerInput(Unit) {
                detectTapGestures(onPress = {
                    val job = scope.launch {
                        progress.snapTo(0f)
                        progress.animateTo(1f, tween(holdMs, easing = LinearEasing))
                        onDone()
                    }
                    tryAwaitRelease()
                    if (progress.value < 1f) { job.cancel(); scope.launch { progress.animateTo(0f, tween(150)) } }
                })
            },
        contentAlignment = Alignment.Center,
    ) {
        Box(Modifier.align(Alignment.CenterStart).fillMaxHeight().fillMaxWidth(progress.value).background(color))
        Text(text, color = Color.White, fontWeight = FontWeight.Bold, fontSize = 17.sp)
    }
}

// ---------- calls ----------

/** The five numbers from the backend's EMERGENCY_CONTACTS (routers/common.py). */
val EMERGENCY_CONTACTS = listOf(
    "112" to "Emergency (all services)",
    "108" to "Ambulance",
    "101" to "Fire & Rescue",
    "1070" to "State disaster control room",
    "1077" to "District disaster control room",
)

/** One tap = the call starts (CALL_PHONE granted), else the dialer opens with the number typed. */
fun call(ctx: Context, number: String) {
    val granted = ContextCompat.checkSelfPermission(ctx, Manifest.permission.CALL_PHONE) == PackageManager.PERMISSION_GRANTED
    val i = Intent(if (granted) Intent.ACTION_CALL else Intent.ACTION_DIAL, Uri.parse("tel:$number"))
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    runCatching { ctx.startActivity(i) }.onFailure {
        ctx.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:$number")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }
}

/** Five call buttons in a row (emergency mode). */
@Composable
fun CallStrip(dark: Boolean = true) {
    val ctx = LocalContext.current
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        EMERGENCY_CONTACTS.forEach { (n, _) ->
            Column(
                Modifier.weight(1f).clip(RoundedCornerShape(12.dp))
                    .background(if (n == "112") P.red else if (dark) P.surface2 else P.surface)
                    .border(1.dp, if (n == "112") P.red else P.line, RoundedCornerShape(12.dp))
                    .clickable { call(ctx, n) }.padding(vertical = 10.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Icon(Icons.Outlined.Call, null, tint = if (n == "112") Color.White else P.ink, modifier = Modifier.size(16.dp))
                Text(n, color = if (n == "112") Color.White else P.ink, fontWeight = FontWeight.Bold, fontSize = 15.sp)
            }
        }
    }
}

// ---------- formatting ----------

fun timeAgo(ms: Long): String {
    if (ms <= 0) return "never"
    val s = (System.currentTimeMillis() - ms) / 1000
    return when {
        s < 60 -> "just now"
        s < 3600 -> "${s / 60} min ago"
        s < 86_400 -> SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date(ms))
        else -> SimpleDateFormat("d MMM HH:mm", Locale.getDefault()).format(Date(ms))
    }
}

fun km(m: Double) = if (m < 1000) "${m.toInt()} m" else "%.1f km".format(m / 1000.0)

fun fmt(x: Double?, digits: Int = 0): String =
    if (x == null || x.isNaN()) "–" else if (digits == 0) "%.0f".format(x) else "%.${digits}f".format(x)

/** 0..360 degrees -> "NE". The direction the wind comes FROM. */
fun compass(deg: Double?): String {
    if (deg == null || deg.isNaN()) return ""
    val names = listOf("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    return names[(((deg % 360) + 360) % 360 / 45.0 + 0.5).toInt() % 8]
}

/** The shelter's kind line (docs/SHELTER_WORKFLOW.md): official | building | camp. */
@androidx.annotation.StringRes
fun shelterKindRes(kind: String): Int = when (kind) {
    "camp" -> org.surakshasetu.app.R.string.shelter_kind_camp
    "building" -> org.surakshasetu.app.R.string.shelter_kind_building
    else -> org.surakshasetu.app.R.string.shelter_kind_official
}

/** Short form for map tap cards (plain text, no Context). */
fun shelterKindText(kind: String): String = when (kind) {
    "camp" -> "Relief camp (temporary)"
    "building" -> "Opened for this emergency"
    else -> "Official shelter"
}
