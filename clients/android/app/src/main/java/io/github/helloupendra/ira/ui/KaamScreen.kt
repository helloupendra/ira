package io.github.helloupendra.ira.ui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import io.github.helloupendra.ira.core.DeviceFrame
import io.github.helloupendra.ira.core.Feed
import io.github.helloupendra.ira.core.IraMode
import io.github.helloupendra.ira.core.Modes
import io.github.helloupendra.ira.device.LinkState
import io.github.helloupendra.ira.voice.CallStatus
import io.github.helloupendra.ira.voice.Turn
import io.github.helloupendra.ira.voice.nowMs
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlinx.coroutines.delay

/** Kaam's colours (the design's Console). */
private object Term {
    val ink = Color(0xFFCFE3D4)
    val bright = Color.White
    val dim = Color(0xFF6F8577)
    val line = Color(0xFF1F2B23)
    val pane = Color(0xFF0E1310)
    val green = Color(0xFF7EE787)
    val amber = Color(0xFFF2C14E)
    val neg = Color(0xFFFF7B72)
}

private val body = 14.sp
private val bodyLine = 21.sp

@Composable
private fun T(text: String, color: Color, modifier: Modifier = Modifier, size: TextUnit = body, lines: Int = Int.MAX_VALUE) =
    Text(text, color = color, fontSize = size, lineHeight = bodyLine, fontFamily = IraMono, maxLines = lines, overflow = TextOverflow.Ellipsis, modifier = modifier)

@Composable
private fun T(text: AnnotatedString, color: Color, modifier: Modifier = Modifier, lines: Int = Int.MAX_VALUE) =
    Text(text, color = color, fontSize = body, lineHeight = bodyLine, fontFamily = IraMono, maxLines = lines, overflow = TextOverflow.Ellipsis, modifier = modifier)

/**
 * Kaam: a terminal that listens. The five bars are docked in the VOICE pane as its level
 * meter; under it the transcript, the answer (with its tools and seconds), an approval as
 * y / n, and what is running. A pane with nothing real to show is left out.
 */
@Composable
fun KaamLayer(stage: ModeStage, role: LayerRole, view: TalkView, handlers: TalkHandlers) {
    val scroll = rememberScrollState()
    Column(Modifier.fillMaxSize().padding(horizontal = 12.dp)) {
        if (view.feed != null) CategoryBar(IraMode.KAAM, view, handlers, Modifier.bleed(12.dp).block(stage, role, 0)) else Bar(view, handlers, Modifier.block(stage, role, 0))
        Voice(view, stage, handlers, Modifier.block(stage, role, 1, move = false))
        Column(Modifier.weight(1f).verticalScroll(scroll)) {
            var index = 2
            view.urgent?.let { Urgent(it, handlers, Modifier.block(stage, role, index++)) }
            view.suggestion?.let { Suggestion(it, handlers, Modifier.block(stage, role, index++)) }
            if (view.setup != null || view.window != null) Lines(view, handlers, Modifier.block(stage, role, index++))
            val caption = view.ui.caption.takeIf { it.isNotBlank() && view.listening }
            if (view.turns.isNotEmpty() || caption != null) Transcript(view, caption, Modifier.block(stage, role, index++))
            view.latest?.takeIf { it.answer.isNotBlank() }?.let { Answer(it, view, handlers, Modifier.block(stage, role, index++)) }
            view.approval?.let { Approval(it, Modifier.block(stage, role, index++)) }
            if (view.approval == null) view.result?.let { (title, detail) -> Result(title, detail, handlers, Modifier.block(stage, role, index++)) }
            if (view.working) Running(view, handlers, Modifier.block(stage, role, index++))
            if (view.ui.micSilent) Pane("mic", "no sound", Modifier.block(stage, role, index++), tone = Tone.WARN) { SilentMicNote(view.ui.micName, Term.amber, handlers, IraMono) }
            if (view.turns.isEmpty() && view.now.isNotEmpty() && caption == null) NowPane(view, handlers, Modifier.block(stage, role, index))
            Gap(10.dp)
        }
    }
}

/** `ira@pixel · work` and the time, with the screen's icons. */
@Composable
private fun Bar(view: TalkView, handlers: TalkHandlers, modifier: Modifier) {
    var time by remember { mutableStateOf(ZonedDateTime.now()) }
    LaunchedEffect(Unit) {
        while (true) {
            time = ZonedDateTime.now()
            delay((60 - time.second) * 1000L)
        }
    }
    val host = view.device.trim().lowercase(Locale.ROOT).substringBefore(' ').ifBlank { "phone" }
    Row(modifier.fillMaxWidth().height(46.dp).padding(start = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Row(Modifier.weight(1f)) {
            T("ira@$host · work", Term.green, size = 13.sp, lines = 1, modifier = Modifier.weight(1f, fill = false))
            if (view.link !is LinkState.Connected) T(" · link down", Term.amber, size = 13.sp, lines = 1)
        }
        HGap(8.dp)
        T(time.format(DateTimeFormatter.ofPattern("HH:mm", Locale.ENGLISH)) + " " + zone(time), Term.dim, size = 13.sp, lines = 1)
        HGap(4.dp)
        for ((icon, label, action) in navItems(view, handlers)) {
            Box(
                Modifier.size(38.dp).clip(RoundedCornerShape(19.dp)).clickable(onClick = action).semantics { contentDescription = label },
                contentAlignment = Alignment.Center,
            ) { Icon(painterResource(icon), contentDescription = null, tint = Term.dim, modifier = Modifier.size(19.dp)) }
        }
    }
}

/** The time zone as a terminal says it: "ist" in India, else a short name, or the offset. */
private fun zone(time: ZonedDateTime): String {
    if (time.offset.totalSeconds == 19_800) return "ist"
    val name = time.zone.getDisplayName(java.time.format.TextStyle.SHORT, Locale.getDefault())
    return if (name.length <= 5 && name.all { it.isLetter() }) name.lowercase(Locale.ROOT) else "utc" + time.offset.id.replace("Z", "")
}

/** How a pane looks: quiet, warning (an approval) or urgent. */
private enum class Tone { PLAIN, WARN, URGENT }

@Composable
private fun Pane(title: String, right: String?, modifier: Modifier = Modifier, tone: Tone = Tone.PLAIN, content: @Composable ColumnScope.() -> Unit) {
    val border = when (tone) {
        Tone.PLAIN -> Term.line
        Tone.WARN -> Color(0xFF6B5417)
        Tone.URGENT -> Color(0xFF7A2E2A)
    }
    val head = when (tone) {
        Tone.PLAIN -> Color.Transparent
        Tone.WARN -> Color(0xFF17130A)
        Tone.URGENT -> Color(0xFF1C0F0E)
    }
    val titleColor = when (tone) {
        Tone.PLAIN -> Term.green
        Tone.WARN -> Term.amber
        Tone.URGENT -> Term.neg
    }
    val shape = RoundedCornerShape(5.dp)
    Column(modifier.fillMaxWidth().padding(top = 9.dp).clip(shape).background(Term.pane).border(BorderStroke(1.dp, border), shape)) {
        Row(Modifier.fillMaxWidth().background(head).padding(horizontal = 11.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(title.uppercase(Locale.ROOT), color = titleColor, fontSize = 12.sp, letterSpacing = 0.08.em, fontFamily = IraMono, modifier = Modifier.weight(1f))
            right?.let { Text(it.uppercase(Locale.ROOT), color = Term.dim, fontSize = 12.sp, letterSpacing = 0.08.em, fontFamily = IraMono, maxLines = 1) }
        }
        Box(Modifier.fillMaxWidth().height(1.dp).background(if (tone == Tone.WARN) Color(0xFF3B3012) else border))
        Column(Modifier.fillMaxWidth().padding(11.dp), content = content)
    }
}

/** A key and what it does ("[y] approve"): tap it. */
@Composable
private fun Key(key: String, label: String, onClick: () -> Unit, lit: Boolean = false, enabled: Boolean = true) {
    Row(
        Modifier.alpha(if (enabled) 1f else 0.45f).clip(RoundedCornerShape(4.dp)).clickable(enabled = enabled, onClick = onClick).padding(vertical = 4.dp, horizontal = 2.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier.widthIn(min = 22.dp).border(BorderStroke(1.dp, if (lit) Term.green else Term.line), RoundedCornerShape(3.dp)).padding(horizontal = 5.dp),
            contentAlignment = Alignment.Center,
        ) { T(key, if (lit) Term.green else Term.ink) }
        HGap(7.dp)
        T(label, Term.dim)
    }
}

@Composable
private fun Keys(content: @Composable () -> Unit) {
    FlowRow(Modifier.fillMaxWidth().padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) { content() }
}

/** VOICE: the five bars (Ira's object, docked here) and what Ira hears, says or does. */
@Composable
private fun Voice(view: TalkView, stage: ModeStage, handlers: TalkHandlers, modifier: Modifier) {
    val ui = view.ui
    val state = voiceState(ui, thinking = true)?.uppercase(Locale.ROOT) ?: "READY"
    val latest = view.latest?.answer.orEmpty()
    val said =
        when {
            view.listening && ui.caption.isNotBlank() -> "“${ui.caption}”"
            ui.status == CallStatus.Speaking && latest.isNotBlank() -> "“${firstSentence(latest)}”"
            view.working -> stepWords(ui).lowercase(Locale.ROOT)
            view.listening -> "listening…"
            else -> "ready · tap the mic or type"
        }
    Pane("voice", state, modifier) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Dock(stage, IraMode.KAAM, 46.dp)
            HGap(14.dp)
            Column(Modifier.weight(1f)) {
                T(said, Term.bright, lines = 2)
                T(linkWords(ui, view.link), Term.dim, lines = 1)
            }
        }
        // While Ira listens or speaks: cancel or stop, as the round button's long form.
        if (view.listening) Keys { Key("esc", "cancel", handlers.onCancel) }
        if (ui.status == CallStatus.Speaking) Keys { Key("s", "stop", handlers.onStop) }
    }
}

private fun firstSentence(text: String): String {
    val plain = text.replace(Regex("[*_`#]"), "").trim()
    val end = Regex("""[.!?।](\s|$)""").find(plain)?.range?.first
    return (if (end != null) plain.substring(0, end + 1) else plain).lowercase(Locale.ROOT)
}

/** The setup checklist and the approval window, as two short lines. */
@Composable
private fun Lines(view: TalkView, handlers: TalkHandlers, modifier: Modifier) {
    Column(modifier.fillMaxWidth().padding(top = 9.dp, start = 4.dp, end = 4.dp)) {
        view.setup?.let { (done, all) ->
            Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(4.dp)).clickable(onClick = handlers.onSetup).padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                T("! get ira ready · $done/$all done", Term.amber, modifier = Modifier.weight(1f))
                T("open ›", Term.dim)
            }
        }
        view.window?.let {
            Row(Modifier.fillMaxWidth().padding(vertical = 2.dp), verticalAlignment = Alignment.CenterVertically) {
                T("● ${it.lowercase(Locale.ROOT)}", Term.green, modifier = Modifier.weight(1f))
                Key("x", "stop", handlers.onWindowStop)
            }
        }
    }
}

/** TRANSCRIPT: what was asked, the newest bright; the earlier answers dim (tap one to read it all). */
@Composable
private fun Transcript(view: TalkView, caption: String?, modifier: Modifier) {
    val turns = view.turns
    val shown = turns.takeLast(8)
    val requester = remember { BringIntoViewRequester() }
    LaunchedEffect(turns.lastOrNull()?.key, caption != null) { requester.bringIntoView() }
    Pane("transcript", if (view.listening) "live" else null, modifier) {
        if (turns.size > shown.size) T("… ${turns.size - shown.size} earlier", Term.dim)
        shown.forEachIndexed { index, turn ->
            val newest = index == shown.size - 1 && caption == null
            turn.question?.let {
                T(
                    "> ${it.text.lowercase(Locale.ROOT)}",
                    if (newest) Term.bright else Term.ink,
                    modifier = (if (newest) Modifier.bringIntoViewRequester(requester) else Modifier).padding(top = if (index == 0) 0.dp else 6.dp),
                )
            }
            if (!newest && turn.answer.isNotBlank()) Earlier(turn)
        }
        if (caption != null) {
            Row(Modifier.bringIntoViewRequester(requester).padding(top = 6.dp)) {
                T("> ${caption.lowercase(Locale.ROOT)}", Term.bright, modifier = Modifier.weight(1f, fill = false))
                Cursor()
            }
        }
    }
}

@Composable
private fun Earlier(turn: Turn) {
    var open by remember(turn.key) { mutableStateOf(false) }
    val words = if (open) turn.answer else turn.answer.replace(Regex("""\s*\n+\s*"""), " ")
    T(words, Term.dim, lines = if (open) Int.MAX_VALUE else 2, modifier = Modifier.clickable { open = !open }.padding(start = 16.dp, top = 2.dp))
}

/** A block cursor that blinks: Ira's words are still coming, or the person's. */
@Composable
private fun Cursor() {
    val blink by rememberInfiniteTransition(label = "cursor").animateFloat(1f, 0f, infiniteRepeatable(tween(530, easing = LinearEasing), RepeatMode.Reverse), label = "blink")
    T("▌", Term.green, modifier = Modifier.alpha(if (blink > 0.5f) 1f else 0f))
}

/** ANSWER: the newest answer, its tools and seconds when known; long-press (or r) to report it. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun Answer(turn: Turn, view: TalkView, handlers: TalkHandlers, modifier: Modifier) {
    val answered = view.ui.answered?.takeIf { !view.working }
    val right =
        answered?.let {
            val tools = if (it.tools == 1) "1 tool" else "${it.tools} tools"
            "$tools · ${String.format(Locale.US, "%.1f", it.seconds)} s"
        }
    val report = turn.reportable
    Pane("answer", right, modifier) {
        Row {
            T(
                answerText(turn.answer, Term.neg, Term.green),
                Term.ink,
                modifier =
                    Modifier.weight(1f, fill = false)
                        .then(if (report != null) Modifier.combinedClickable(onClick = {}, onLongClick = { handlers.onReport(report) }, onLongClickLabel = "Report this answer") else Modifier),
            )
            if (view.working && view.ui.status == CallStatus.Thinking) Cursor()
        }
        if (report != null && !view.working) Keys { Key("r", "report", { handlers.onReport(report) }) }
    }
}

/** APPROVAL REQUIRED: y / n, or the PIN (the same flow as ever, in the terminal's look). */
@Composable
private fun Approval(approval: ApprovalView, modifier: Modifier) {
    val card = approval.card
    var pin by remember(card.id) { mutableStateOf("") }
    Pane("approval required", "1", modifier, tone = Tone.WARN) {
        T("$ ${card.summary}", Term.bright)
        T("${card.tool.replace('_', ' ')} · ${if (card.needsPin) "needs your pin" else "needs your yes"}", Term.dim)
        if (!card.needsPin) {
            Keys {
                Key("y", "approve", approval.onYes, lit = true, enabled = card.canApprove && !approval.busy)
                Key("n", "deny", approval.onNo, enabled = !approval.busy)
            }
        } else {
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                T("pin ", Term.dim)
                PinField(pin, { pin = it }, Term.bright, Term.line, Term.dim, Modifier.weight(1f), IraMono, RoundedCornerShape(4.dp))
            }
            Keys {
                Key(
                    "⏎",
                    if (approval.busy) "checking…" else "confirm",
                    {
                        val typed = pin
                        pin = ""
                        approval.onPin(typed)
                    },
                    lit = true,
                    enabled = !approval.busy && pin.length >= 4,
                )
                approval.onFingerprint?.let { Key("f", "fingerprint", it, enabled = !approval.busy) }
                Key("esc", "not now", approval.onDismiss)
            }
            T("never say a pin aloud", Term.dim, size = 12.sp)
        }
        approval.outcome?.let { T("! $it", Term.neg, modifier = Modifier.padding(top = 6.dp)) }
    }
}

@Composable
private fun Result(title: String, detail: String?, handlers: TalkHandlers, modifier: Modifier) {
    Pane(if (title.startsWith("Done")) "done" else "result", null, modifier) {
        T(title, Term.bright)
        detail?.let { T(it, Term.dim) }
        Keys { Key("⏎", "ok", handlers.onResultClose) }
    }
}

/** RUNNING: the answer Ira is working on, a block for each tool done, its seconds, and stop. */
@Composable
private fun Running(view: TalkView, handlers: TalkHandlers, modifier: Modifier) {
    val ui = view.ui
    var now by remember { mutableDoubleStateOf(nowMs()) }
    LaunchedEffect(ui.askedAt) {
        while (true) {
            now = nowMs()
            delay(1000)
        }
    }
    val seconds = ui.askedAt?.let { ((now - it) / 1000).toInt() } ?: 0
    Pane("running", "1", modifier) {
        T(stepWords(ui).lowercase(Locale.ROOT), Term.ink)
        Row(Modifier.padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            T("█".repeat(ui.stepsDone.size.coerceAtMost(12)), Term.green)
            Cursor()
            HGap(8.dp)
            T(listOf(runningWords(ui, seconds), "phone").filter { it.isNotBlank() }.joinToString(" · "), Term.dim, modifier = Modifier.weight(1f), lines = 1)
            Key("s", "stop", handlers.onStop)
        }
    }
}

/** URGENT: an alert that breaks through every mode. */
@Composable
private fun Urgent(event: DeviceFrame.Event, handlers: TalkHandlers, modifier: Modifier) {
    val feed = event.feed
    val title = if (feed != null) "${feed.category} · ${feed.section}".lowercase() else "urgent"
    Pane(title, if (feed != null) Feed.stamp(feed.at).lowercase() + " ist" else clock(event.at), modifier, tone = Tone.URGENT) {
        T(answerText(event.title.ifBlank { event.text }, Term.neg, Term.green), Term.bright)
        if (event.title.isNotBlank() && event.text.isNotBlank()) T(event.text, Term.dim)
        Keys {
            // A feed item opens where it is; both answer it.
            if (feed != null) Key("d", "dekho", handlers.onUrgentOpen, lit = true) else Key("m", "market mode kholo", handlers.onUrgentMarket, lit = true)
            Key("⏎", "theek hai", handlers.onUrgentOk)
        }
    }
}

/** A mode suggestion from Ira: Haan, Abhi nahi, and Roz khud karo when offered. */
@Composable
private fun Suggestion(suggestion: Modes.Suggestion, handlers: TalkHandlers, modifier: Modifier) {
    Pane("mode", clock(null), modifier) {
        T(suggestion.text, Term.bright)
        Keys {
            Key("y", "haan", { handlers.onSuggestion(true, false) }, lit = true)
            Key("n", "abhi nahi", { handlers.onSuggestion(false, false) })
            if (suggestion.daily) Key("r", "roz khud karo", { handlers.onSuggestion(true, true) })
        }
    }
}

/** NOW, before anything is asked: the newest Drop item and the devices that are on. */
@Composable
private fun NowPane(view: TalkView, handlers: TalkHandlers, modifier: Modifier) {
    Pane("now", null, modifier) {
        for (card in view.now) {
            Row(
                Modifier.fillMaxWidth().then(if (card.opens == io.github.helloupendra.ira.core.Now.Opens.DROP) Modifier.clickable(onClick = handlers.onDrop) else Modifier).padding(vertical = 2.dp),
            ) {
                T(card.label.lowercase(Locale.ROOT), Term.dim, modifier = Modifier.widthIn(min = 76.dp))
                Column(Modifier.weight(1f)) {
                    T(card.value, Term.ink, lines = 1)
                    T(card.detail, Term.dim, lines = 1)
                }
            }
        }
    }
}
