package io.github.helloupendra.ira.ui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.painter.Painter
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.helloupendra.ira.R
import io.github.helloupendra.ira.core.ActionCard
import io.github.helloupendra.ira.core.DeviceFrame
import io.github.helloupendra.ira.core.Feed
import io.github.helloupendra.ira.core.Figures
import io.github.helloupendra.ira.core.IraMode
import io.github.helloupendra.ira.core.Markup
import io.github.helloupendra.ira.core.Modes
import io.github.helloupendra.ira.core.Now
import io.github.helloupendra.ira.core.Steps
import io.github.helloupendra.ira.device.LinkState
import io.github.helloupendra.ira.modes.ModeKeeper
import io.github.helloupendra.ira.voice.CallStatus
import io.github.helloupendra.ira.voice.CallUi
import io.github.helloupendra.ira.voice.TalkMode
import io.github.helloupendra.ira.voice.Transcript
import io.github.helloupendra.ira.voice.Turn
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/*
 * What the three modes' screens are made of. Every word, number and line on them comes from
 * the server or the phone (the conversation, Ira's steps, the approval waiting, the market
 * feed, the device link); a part with nothing real to show is left out.
 */

/** A pending action and the existing approval flow's handlers: a mode only changes how it looks. */
class ApprovalView(
    val card: ActionCard,
    val busy: Boolean,
    val outcome: String?,
    val onYes: () -> Unit,
    val onNo: () -> Unit,
    val onPin: (String) -> Unit,
    val onDismiss: () -> Unit,
    val onFingerprint: (() -> Unit)?,
)

/** Everything a mode's screen shows. */
@Immutable
class TalkView(
    val ui: CallUi,
    val turns: List<Turn>,
    val link: LinkState,
    val device: String,
    val now: List<Now.Card>,
    /** The setup checklist: steps done and in all; null when complete or hidden. */
    val setup: Pair<Int, Int>?,
    /** This phone's approval window, in words ("Approvals open · 12 min left"). */
    val window: String?,
    val approval: ApprovalView?,
    /** What the last confirmed action did: title, detail. */
    val result: Pair<String, String?>?,
    val urgent: DeviceFrame.Event?,
    val suggestion: Modes.Suggestion?,
    val market: ModeKeeper.MarketRead,
    val canNew: Boolean,
    /** The person's feed (Market, GitHub): null when they have none. */
    val feed: FeedView? = null,
) {
    val listening: Boolean
        get() = ui.listening && ui.status != CallStatus.Ended
    val working: Boolean
        get() = ui.step != null
    val latest: Turn?
        get() = turns.lastOrNull()
}

/** What the person can do from a mode's screen. */
class TalkHandlers(
    val onNew: () -> Unit,
    val onDrop: () -> Unit,
    val onSkills: () -> Unit,
    val onSettings: () -> Unit,
    val onSetup: () -> Unit,
    val onWindowStop: () -> Unit,
    val onReport: (Transcript.Line) -> Unit,
    /** Stop Ira: her voice, or the answer she is working on. */
    val onStop: () -> Unit,
    /** End listening without sending (Cancel). */
    val onCancel: () -> Unit,
    val onOpenAppSettings: () -> Unit,
    val onResultClose: () -> Unit,
    val onUrgentOk: () -> Unit,
    val onUrgentMarket: () -> Unit,
    /** Haan, Abhi nahi, Roz khud karo. */
    val onSuggestion: (yes: Boolean, daily: Boolean) -> Unit,
    /** Dekho: the urgent feed item's category, and the item answered. */
    val onUrgentOpen: () -> Unit = {},
    /** Chat (null), or a category and section of the feed. */
    val onPlace: (Feed.Place?) -> Unit = {},
    /** Theek hai on a high feed item. */
    val onAck: (Long) -> Unit = {},
    /** The page of feed items before the oldest shown. */
    val onOlder: () -> Unit = {},
    val onRetry: () -> Unit = {},
)

// The look.

val IraMono = FontFamily(Font(R.font.jetbrains_mono))

/** The talk screen's colours in each mode, for the parts shared with the rest of the app. */
fun presenceFor(mode: IraMode): PresenceColors =
    when (mode) {
        IraMode.SUKOON ->
            PresenceColors(
                bg = Color.White,
                ink = Color(0xFF111113),
                muted = Color(0xFF8A8A90),
                faint = Color(0xFFB4B4BA),
                line = Color(0xFFECECEE),
                card = Color(0xFFF7F7F8),
                raised = Color.White,
                green = Color(0xFF1F6F5C),
                greenDeep = Color(0xFF111113),
                warn = Color(0xFF9A6512),
                down = Color(0xFFD64545),
                dark = false,
            )
        IraMode.KAAM ->
            PresenceColors(
                bg = Color(0xFF0A0D0B),
                ink = Color(0xFFCFE3D4),
                muted = Color(0xFF6F8577),
                faint = Color(0xFF4B5C51),
                line = Color(0xFF1F2B23),
                card = Color(0xFF0E1310),
                raised = Color(0xFF121A14),
                green = Color(0xFF7EE787),
                greenDeep = Color(0xFF2C6B37),
                warn = Color(0xFFF2C14E),
                down = Color(0xFFFF7B72),
                dark = true,
            )
        IraMode.MARKET ->
            PresenceColors(
                bg = Color(0xFF060B14),
                ink = Color(0xFFDFF3FF),
                muted = Color(0xFF7F9BB5),
                faint = Color(0xFF4C6680),
                line = Color(0x2E8CC8FF),
                card = Color(0x1782BEFF),
                raised = Color(0x2082BEFF),
                green = Color(0xFF6EE7FF),
                greenDeep = Color(0xFF1B6F8C),
                warn = Color(0xFFFFC46B),
                down = Color(0xFFFF8B8B),
                dark = true,
            )
    }

/** Ira's words with their Markdown, and signed money and percentages in [down] or [up]. */
fun answerText(text: String, down: Color, up: Color?): AnnotatedString =
    buildAnnotatedString {
        for (span in Markup.spans(text)) {
            withStyle(
                SpanStyle(
                    fontWeight = if (span.bold) FontWeight.SemiBold else null,
                    fontStyle = if (span.italic) FontStyle.Italic else null,
                    fontFamily = if (span.code) FontFamily.Monospace else null,
                ),
            ) {
                var at = 0
                for (figure in Figures.signed(span.text)) {
                    append(span.text.substring(at, figure.start))
                    val colour = if (figure.up) up else down
                    // The sign stays on the line of its number (a word joiner after it).
                    val words = span.text.substring(figure.start, figure.start + 1) + "\u2060" + span.text.substring(figure.start + 1, figure.end)
                    if (colour == null) append(words) else withStyle(SpanStyle(color = colour)) { append(words) }
                    at = figure.end
                }
                append(span.text.substring(at))
            }
        }
    }

/**
 * What Ira is doing now, in a word, for the state labels. [thinking]: say so while she works
 * (Kaam's VOICE pane); Sukoon and Market show the work in their running line instead.
 */
fun voiceState(ui: CallUi, thinking: Boolean = false): String? =
    when {
        ui.status == CallStatus.Speaking -> "Speaking"
        ui.status == CallStatus.Thinking || ui.step != null -> if (thinking) "Thinking" else null
        ui.listening && ui.status == CallStatus.Hearing -> "Hearing you"
        ui.listening && (ui.status == CallStatus.Connecting || ui.status == CallStatus.Reconnecting) -> "Connecting"
        ui.listening -> "Listening"
        else -> null
    }

/** How Ira hears and whether the phone's tools are on, in words. */
fun linkWords(ui: CallUi, link: LinkState): String {
    val hears =
        when {
            ui.mode == TalkMode.LIVE && ui.status != CallStatus.Ended -> "live call"
            ui.mode == TalkMode.PHONE -> "phone recognition"
            else -> "typing"
        }
    val tools =
        when (link) {
            is LinkState.Connected -> "phone tools on"
            is LinkState.Connecting -> "connecting"
            is LinkState.Waiting -> "reconnecting"
            is LinkState.Refused -> "not paired"
            is LinkState.Off -> "phone tools off"
        }
    return "$hears · $tools"
}

/** "Urgent · 11:42": the event's time (or now), on this phone's clock. */
fun clock(at: Double?): String =
    DateTimeFormatter.ofPattern("HH:mm").format((at?.let { Instant.ofEpochMilli((it * 1000).toLong()) } ?: Instant.now()).atZone(ZoneId.systemDefault()))

/** The seconds an answer has taken so far, and the tools done: "2 tools · 12 s". */
fun runningWords(ui: CallUi, seconds: Int): String {
    val tools = ui.stepsDone.size
    val parts = ArrayList<String>()
    if (tools > 0) parts += if (tools == 1) "1 tool" else "$tools tools"
    if (seconds >= 1) parts += "$seconds s"
    return parts.joinToString(" · ")
}

/** The step in words, without its seconds (they are shown apart). */
fun stepWords(ui: CallUi): String = ui.step ?: Steps.THINKING

// Small shared parts.

/** The screen's icons: New (with a conversation), Drop, Skills and Settings. */
fun navItems(view: TalkView, handlers: TalkHandlers): List<Triple<Int, String, () -> Unit>> =
    buildList {
        if (view.canNew) add(Triple(R.drawable.ic_new, "New", handlers.onNew))
        add(Triple(R.drawable.ic_drop, "Drop", handlers.onDrop))
        add(Triple(R.drawable.ic_skills, "Skills", handlers.onSkills))
        add(Triple(R.drawable.ic_settings, "Settings", handlers.onSettings))
    }

/** New, Drop, Skills and Settings, tinted for the mode. */
@Composable
fun RowScope.NavIcons(view: TalkView, handlers: TalkHandlers, tint: Color) {
    for ((icon, label, action) in navItems(view, handlers)) IconAction(icon, label, action, tint = tint)
}

/** A thin line that moves while Ira works: no progress is claimed, only that she is busy. */
@Composable
fun BusyLine(color: Color, track: Color, modifier: Modifier = Modifier, height: Dp = 1.dp) {
    val transition = rememberInfiniteTransition(label = "busy")
    val x by transition.animateFloat(0f, 1f, infiniteRepeatable(tween(1400, easing = LinearEasing)), label = "sweep")
    Canvas(modifier.fillMaxWidth().height(height)) {
        drawRect(track)
        val w = size.width * 0.28f
        val left = -w + (size.width + w) * x
        drawRect(color, topLeft = Offset(left.coerceAtLeast(0f), 0f), size = androidx.compose.ui.geometry.Size((left + w).coerceAtMost(size.width) - left.coerceAtLeast(0f), size.height))
    }
}

/** The look of one mode's ask bar. */
class AskStyle(
    val shape: Shape,
    val fill: Color,
    val border: Color,
    val text: Color,
    val hint: Color,
    val button: Color,
    val icon: Color,
    val buttonShape: Shape,
    val font: FontFamily?,
    val prompt: String?,
    val promptColor: Color,
    val size: TextUnit,
)

fun askStyle(mode: IraMode): AskStyle =
    when (mode) {
        IraMode.SUKOON ->
            AskStyle(RoundedCornerShape(999.dp), Color.White, Color(0xFFE4E4E8), Color(0xFF111113), Color(0xFFA0A0A6), Color(0xFF111113), Color.White, CircleShape, null, null, Color.Unspecified, 16.sp)
        IraMode.KAAM ->
            AskStyle(RoundedCornerShape(5.dp), Color(0xFF0E1310), Color(0xFF1F2B23), Color(0xFFCFE3D4), Color(0xFF4B5C51), Color(0xFF7EE787), Color(0xFF0A0D0B), RoundedCornerShape(4.dp), IraMono, "›", Color(0xFF7EE787), 15.sp)
        IraMode.MARKET ->
            AskStyle(RoundedCornerShape(999.dp), Color(0x1282BEFF), Color(0x388CC8FF), Color(0xFFDFF3FF), Color(0xFF5D7894), Color(0xFF6EE7FF), Color(0xFF04121C), CircleShape, null, null, Color.Unspecified, 16.sp)
    }

/** Type, or press the mic; the mic becomes Send while there is text (the talk screen's ask pill, per mode). */
@Composable
fun ModeAsk(
    style: AskStyle,
    value: String,
    onValueChange: (String) -> Unit,
    placeholder: String,
    micIcon: Painter,
    micLabel: String,
    onMic: () -> Unit,
    onSend: () -> Unit,
    sending: Boolean,
    modifier: Modifier = Modifier,
    /** In place of the mic, always there (Ira's object inside a category); Send shows before it while typing. */
    trailing: (@Composable () -> Unit)? = null,
) {
    val typing = value.isNotBlank()
    Row(
        modifier
            .clip(style.shape)
            .background(style.fill)
            .border(BorderStroke(1.dp, style.border), style.shape)
            .padding(start = if (style.prompt != null) 12.dp else 20.dp, end = 6.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        if (style.prompt != null) Text(style.prompt, color = style.promptColor, fontFamily = style.font, fontSize = style.size)
        Box(Modifier.weight(1f), contentAlignment = Alignment.CenterStart) {
            if (value.isEmpty()) Text(placeholder, fontSize = style.size, color = style.hint, fontFamily = style.font, maxLines = 1)
            BasicTextField(
                value = value,
                onValueChange = onValueChange,
                textStyle = TextStyle(fontSize = style.size, color = style.text, fontFamily = style.font),
                cursorBrush = SolidColor(style.button),
                maxLines = 4,
                modifier = Modifier.fillMaxWidth(),
            )
        }
        if (trailing == null || typing) {
            Box(
                Modifier
                    .size(42.dp)
                    .clip(style.buttonShape)
                    .background(style.button.copy(alpha = if (sending) 0.5f else 1f))
                    .clickable(enabled = !sending, onClick = if (typing) onSend else onMic)
                    .semantics { contentDescription = if (typing) "Send" else micLabel },
                contentAlignment = Alignment.Center,
            ) {
                Icon(if (typing) painterResource(R.drawable.ic_send) else micIcon, contentDescription = null, tint = style.icon, modifier = Modifier.size(20.dp))
            }
        }
        trailing?.invoke()
    }
}

/** A PIN field in a mode's colours: digits only, never shown. */
@Composable
fun PinField(value: String, onValueChange: (String) -> Unit, text: Color, line: Color, hint: Color, modifier: Modifier = Modifier, font: FontFamily? = null, shape: Shape = RoundedCornerShape(999.dp)) {
    Box(
        modifier.clip(shape).border(BorderStroke(1.dp, line), shape).padding(horizontal = 14.dp).heightIn(min = 42.dp),
        contentAlignment = Alignment.CenterStart,
    ) {
        if (value.isEmpty()) Text("PIN", color = hint, fontSize = 15.sp, fontFamily = font)
        BasicTextField(
            value = value,
            onValueChange = { typed -> onValueChange(typed.filter { it.isDigit() }.take(12)) },
            singleLine = true,
            textStyle = TextStyle(fontSize = 16.sp, color = text, fontFamily = font, letterSpacing = 3.sp),
            cursorBrush = SolidColor(text),
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
            modifier = Modifier.fillMaxWidth().semantics { contentDescription = "Your action PIN" },
        )
    }
}

/** A pill button in any colours: filled, or with a hairline. */
@Composable
fun ModeButton(
    text: String,
    onClick: () -> Unit,
    fill: Color,
    textColor: Color,
    modifier: Modifier = Modifier,
    border: Color = Color.Transparent,
    enabled: Boolean = true,
    height: Dp = 44.dp,
    font: FontFamily? = null,
    size: TextUnit = 16.sp,
    shape: Shape = RoundedCornerShape(999.dp),
) {
    Box(
        modifier
            .heightIn(min = height)
            .clip(shape)
            .background(fill)
            .border(BorderStroke(1.dp, border), shape)
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = 18.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(text, color = textColor.copy(alpha = if (enabled) 1f else 0.45f), fontSize = size, fontWeight = FontWeight.SemiBold, fontFamily = font, maxLines = 1)
    }
}

/** A small dot, for "live" and the link. */
@Composable
fun Dot(color: Color, size: Dp = 6.dp) {
    Box(Modifier.size(size).clip(CircleShape).background(color))
}

/** Space between two parts. */
@Composable
fun Gap(height: Dp) = Spacer(Modifier.height(height))

@Composable
fun HGap(width: Dp) = Spacer(Modifier.width(width))
