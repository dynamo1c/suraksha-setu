package org.surakshasetu.app.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/**
 * "Light Neutral Slate", the dashboard's palette (dashboard/src/index.css): slate neutrals, one blue
 * accent, semantic red / amber / green. Normal mode is light; emergency mode is dark and high
 * contrast (black saves battery on OLED screens).
 */
@Immutable
data class Palette(
    val ink: Color, val ink2: Color, val muted: Color, val faint: Color,
    val line: Color, val surface: Color, val surface2: Color, val bg: Color,
    val blue: Color, val blueSoft: Color,
    val green: Color, val greenSoft: Color,
    val amber: Color, val amberSoft: Color,
    val red: Color, val redSoft: Color,
    val teal: Color, val violet: Color,
    val dark: Boolean,
)

val LightPalette = Palette(
    ink = Color(0xFF0F172A), ink2 = Color(0xFF334155), muted = Color(0xFF475569), faint = Color(0xFF94A3B8),
    line = Color(0xFFE2E8F0), surface = Color(0xFFFFFFFF), surface2 = Color(0xFFF8FAFC), bg = Color(0xFFF1F5F9),
    blue = Color(0xFF2563EB), blueSoft = Color(0xFFEFF6FF),
    green = Color(0xFF059669), greenSoft = Color(0xFFECFDF5),
    amber = Color(0xFFD97706), amberSoft = Color(0xFFFFFBEB),
    red = Color(0xFFDC2626), redSoft = Color(0xFFFEF2F2),
    teal = Color(0xFF0D9488), violet = Color(0xFF7C3AED), dark = false,
)

val DarkPalette = Palette(
    ink = Color(0xFFF8FAFC), ink2 = Color(0xFFE2E8F0), muted = Color(0xFFA3B1C6), faint = Color(0xFF64748B),
    line = Color(0xFF1E293B), surface = Color(0xFF0B1220), surface2 = Color(0xFF111A2E), bg = Color(0xFF000000),
    blue = Color(0xFF60A5FA), blueSoft = Color(0xFF172554),
    green = Color(0xFF22C55E), greenSoft = Color(0xFF052E16),
    amber = Color(0xFFFBBF24), amberSoft = Color(0xFF422006),
    red = Color(0xFFEF4444), redSoft = Color(0xFF450A0A),
    teal = Color(0xFF2DD4BF), violet = Color(0xFFA78BFA), dark = true,
)

/**
 * Colour rules for the whole app (map, legend, pills). One meaning per colour, so a citizen never
 * mistakes a hospital for a danger:
 *   RED    = danger only: hazard zones, blocked roads, SOS / NEED HELP, the emergency itself.
 *   AMBER  = warnings: flooded roads, rivers at warning level, risky roads, reports waiting.
 *   GREEN  = safety: shelters, "I'm safe", checked in.
 *   BLUE   = you and your route (and hospitals' medical cross, drawn small on white).
 *   TEAL   = water information: river gauges (ring coloured by their own severity).
 */
object MapColors {
    const val DANGER = 0xFFDC2626.toInt()
    const val DANGER_DARK = 0xFFEF4444.toInt()
    const val WARNING = 0xFFD97706.toInt()
    const val WARNING_DARK = 0xFFF59E0B.toInt()
    const val SAFE = 0xFF059669.toInt()
    const val SAFE_DARK = 0xFF10B981.toInt()
    const val YOU = 0xFF2563EB.toInt()
    const val YOU_DARK = 0xFF60A5FA.toInt()
    const val WATER = 0xFF0D9488.toInt()
    const val HOSPITAL_CROSS = 0xFF2563EB.toInt()
    const val HOME = 0xFF7C3AED.toInt()
    const val NEUTRAL = 0xFF64748B.toInt()

    fun hex(c: Int) = String.format("#%06X", c and 0xFFFFFF)
}

val LocalPalette = staticCompositionLocalOf { LightPalette }

/** Short access: `P.blue`, `P.ink` ... inside composables. */
val P: Palette @Composable get() = LocalPalette.current

private val AppType = Typography(
    displayLarge = TextStyle(fontSize = 56.sp, fontWeight = FontWeight.Light, letterSpacing = (-1.5).sp),
    displaySmall = TextStyle(fontSize = 36.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.5).sp),
    headlineMedium = TextStyle(fontSize = 26.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.3).sp),
    headlineSmall = TextStyle(fontSize = 22.sp, fontWeight = FontWeight.Bold),
    titleLarge = TextStyle(fontSize = 19.sp, fontWeight = FontWeight.SemiBold),
    titleMedium = TextStyle(fontSize = 16.sp, fontWeight = FontWeight.SemiBold),
    titleSmall = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold),
    bodyLarge = TextStyle(fontSize = 16.sp, lineHeight = 23.sp),
    bodyMedium = TextStyle(fontSize = 14.sp, lineHeight = 20.sp),
    bodySmall = TextStyle(fontSize = 13.sp, lineHeight = 18.sp),
    labelLarge = TextStyle(fontSize = 15.sp, fontWeight = FontWeight.SemiBold),
    labelMedium = TextStyle(fontSize = 12.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.6.sp),
    labelSmall = TextStyle(fontSize = 11.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.8.sp),
)

@Composable
fun SurakshaTheme(dark: Boolean = false, content: @Composable () -> Unit) {
    val p = if (dark) DarkPalette else LightPalette
    val scheme = if (dark) darkColorScheme(
        primary = p.blue, onPrimary = Color.Black, background = p.bg, surface = p.surface, onSurface = p.ink,
        onBackground = p.ink, error = p.red, surfaceVariant = p.surface2, onSurfaceVariant = p.muted, outline = p.line,
    ) else lightColorScheme(
        primary = p.blue, onPrimary = Color.White, background = p.bg, surface = p.surface, onSurface = p.ink,
        onBackground = p.ink, error = p.red, surfaceVariant = p.surface2, onSurfaceVariant = p.muted, outline = p.line2(),
        secondaryContainer = p.blueSoft, onSecondaryContainer = p.blue, primaryContainer = p.blueSoft,
    )
    androidx.compose.runtime.CompositionLocalProvider(LocalPalette provides p) {
        MaterialTheme(colorScheme = scheme, typography = AppType, content = content)
    }
}

private fun Palette.line2() = if (dark) Color(0xFF334155) else Color(0xFFCBD5E1)

/** Colour for a risk / severity level (server levels: LOW/MODERATE/HIGH/SEVERE, gauges NORMAL..EXTREME_DANGER). */
@Composable
fun levelColor(level: String?): Color = when (level?.uppercase()) {
    "SEVERE", "EXTREME_DANGER", "EMERGENCY", "DANGER", "HELP" -> P.red
    "HIGH", "WARNING", "AT_RISK" -> P.amber
    "MODERATE" -> Color(0xFFCA8A04)
    "LOW", "NORMAL", "SAFE", "SHELTER", "OK" -> P.green
    else -> P.faint
}

@Composable
fun levelSoft(level: String?): Color = when (level?.uppercase()) {
    "SEVERE", "EXTREME_DANGER", "EMERGENCY", "DANGER", "HELP" -> P.redSoft
    "HIGH", "WARNING", "MODERATE", "AT_RISK" -> P.amberSoft
    "LOW", "NORMAL", "SAFE", "SHELTER", "OK" -> P.greenSoft
    else -> P.surface2
}
