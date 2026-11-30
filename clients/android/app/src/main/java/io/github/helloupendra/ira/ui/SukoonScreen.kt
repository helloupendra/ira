package io.github.helloupendra.ira.ui

import androidx.compose.animation.core.animateDpAsState
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import io.github.helloupendra.ira.core.DeviceFrame
import io.github.helloupendra.ira.core.Feed
import io.github.helloupendra.ira.core.IraMode
import io.github.helloupendra.ira.core.Modes
import io.github.helloupendra.ira.core.Now
import io.github.helloupendra.ira.device.LinkState
import io.github.helloupendra.ira.voice.Turn
import io.github.helloupendra.ira.voice.nowMs
import java.time.LocalDate
import java.time.LocalTime
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.delay

/** Sukoon's colours (the design's Whisper, light). */
private object Paper {
    val ink = Color(0xFF111113)
    val dim = Color(0xFF9A9AA0)
    val soft = Color(0xFF55555C)
    val line = Color(0xFFECECEE)
    val edge = Color(0xFFD9D9DE)
    val down = Color(0xFFD64545)
    val alert = Color(0xFFD92D20)
    val up = Color(0xFF1F8A5B)
    val wash = Color(0xFFF5F5F7)
}

/**
 * Sukoon: white paper and one soft pearl, the last question small and grey, the last answer
 * in large words; under them the answer Ira is working on and an approval as single lines.
 * An urgent alert turns it warm and offers Market mode; a suggestion asks in large words.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SukoonLayer(stage: ModeStage, role: LayerRole, view: TalkView, handlers: TalkHandlers) {
    Column(Modifier.fillMaxSize()) {
        if (view.feed != null) {
            // With a feed: Chat, Market, GitHub across the top, in place of the title.
            CategoryBar(IraMode.SUKOON, view, handlers, Modifier.block(stage, role, 0))
        } else {
            Row(Modifier.fillMaxWidth().height(48.dp).padding(start = 26.dp, end = 4.dp).block(stage, role, 0), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.weight(1f)) {
                    // Only when something is off: a calm screen says nothing about the link.
                    if (view.link !is LinkState.Connected) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Dot(Paper.dim)
                            HGap(8.dp)
                            Text(linkWords(view.ui, view.link), fontSize = 13.sp, color = Paper.dim, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                    }
                }
                NavIcons(view, handlers, Color(0xFF8A8A90))
            }
        }
        SetupAndWindow(view, handlers, Modifier.padding(horizontal = 26.dp).block(stage, role, 1))
        // With the keyboard up the pearl makes room for the words; the object follows its dock.
        val typing = WindowInsets.isImeVisible
        val pearl by animateDpAsState(if (typing) 84.dp else 148.dp, label = "pearl")
        val above by animateDpAsState(if (typing) 4.dp else 26.dp, label = "above")
        Box(Modifier.fillMaxWidth().padding(top = above), contentAlignment = Alignment.Center) { Dock(stage, IraMode.SUKOON, pearl) }
        StateLine(view, handlers, Modifier.fillMaxWidth().padding(top = 10.dp).block(stage, role, 2))
        Box(Modifier.weight(1f).fillMaxWidth().clipToBounds()) {
            val urgent = view.urgent
            val suggestion = view.suggestion
            when {
                urgent != null -> Urgent(urgent, stage, role, handlers)
                suggestion != null -> Suggestion(suggestion, stage, role, handlers)
                else -> Words(view, stage, role, handlers)
            }
        }
        Column(Modifier.fillMaxWidth().padding(horizontal = 26.dp)) {
            if (view.working) Running(view, Modifier.block(stage, role, 5))
            view.approval?.let { Approval(it, Modifier.block(stage, role, 6)) }
            if (view.approval == null) view.result?.let { (title, detail) -> Result(title, detail, handlers.onResultClose, Modifier.block(stage, role, 6)) }
        }
    }
}

/** "Listening · Cancel", "Thinking", "Speaking": under the pearl, only while it is so. */
@Composable
private fun StateLine(view: TalkView, handlers: TalkHandlers, modifier: Modifier) {
    val state = voiceState(view.ui)
    Row(modifier.height(28.dp), horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically) {
        if (state == null) return@Row
        Text(state, fontSize = 14.sp, color = Paper.dim)
        if (view.listening) {
            Text(" · ", fontSize = 14.sp, color = Paper.dim)
            Text("Cancel", fontSize = 14.sp, color = Paper.soft, fontWeight = FontWeight.Medium, modifier = Modifier.clip(RoundedCornerShape(6.dp)).clickable(onClick = handlers.onCancel).padding(4.dp))
        } else if (view.ui.status == io.github.helloupendra.ira.voice.CallStatus.Speaking) {
            Text(" · ", fontSize = 14.sp, color = Paper.dim)
            Text("Stop", fontSize = 14.sp, color = Paper.soft, fontWeight = FontWeight.Medium, modifier = Modifier.clip(RoundedCornerShape(6.dp)).clickable(onClick = handlers.onStop).padding(4.dp))
        }
    }
}

/** The setup checklist and the approval window, each as one quiet line. */
@Composable
private fun SetupAndWindow(view: TalkView, handlers: TalkHandlers, modifier: Modifier) {
    val setup = view.setup
    val window = view.window
    if (setup == null && window == null) return
    Column(modifier, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        setup?.let { (done, all) ->
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Paper.wash).clickable(onClick = handlers.onSetup).padding(horizontal = 16.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Get Ira ready", fontSize = 15.sp, fontWeight = FontWeight.Medium, color = Paper.ink, modifier = Modifier.weight(1f))
                Text("$done of $all done  ›", fontSize = 14.sp, color = Paper.dim)
            }
        }
        window?.let {
            Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Dot(Color(0xFF34C759))
                HGap(8.dp)
                Text(it, fontSize = 14.sp, color = Paper.soft, modifier = Modifier.weight(1f))
                Text("Stop", fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = Paper.ink, modifier = Modifier.clip(RoundedCornerShape(6.dp)).clickable(onClick = handlers.onWindowStop).padding(6.dp))
            }
        }
    }
}

/** The conversation: the newest exchange large under the pearl, the earlier ones above it. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun Words(view: TalkView, stage: ModeStage, role: LayerRole, handlers: TalkHandlers) {
    val ui = view.ui
    val turns = view.turns
    val caption = ui.caption.takeIf { it.isNotBlank() && view.listening }
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val page = maxHeight
        val last = turns.size - 1 + (if (caption != null || ui.micSilent) 1 else 0)
        // Open at the newest exchange, under the pearl; the earlier ones are above it.
        val list = rememberLazyListState(initialFirstVisibleItemIndex = last.coerceAtLeast(0))
        // The newest exchange stays under the pearl, also when the lines below it come and go.
        LaunchedEffect(turns.lastOrNull()?.key, caption != null, ui.micSilent, page) { if (last >= 0) list.scrollToItem(last) }
        LazyColumn(state = list, modifier = Modifier.fillMaxSize().padding(horizontal = 26.dp)) {
            if (turns.isEmpty() && caption == null && !ui.micSilent) {
                item { Greeting(view.now, handlers, Modifier.block(stage, role, 3)) }
            }
            itemsIndexed(turns, key = { _, turn -> turn.key }) { index, turn ->
                if (index == turns.size - 1 && caption == null && !ui.micSilent) {
                    Latest(turn, page, stage, role, handlers)
                } else {
                    Earlier(turn, handlers, Modifier.block(stage, role, 3))
                }
            }
            if (ui.micSilent) {
                item { Box(Modifier.heightIn(min = page).padding(top = 14.dp)) { SilentMicNote(ui.micName, Paper.alert, handlers) } }
            } else if (caption != null) {
                item {
                    Box(Modifier.fillMaxWidth().heightIn(min = page).padding(top = 14.dp)) {
                        Text("“$caption”", fontSize = 24.sp, lineHeight = 31.sp, color = Paper.ink, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth())
                    }
                }
            }
        }
    }
}

/** The size of Ira's large words: the design's for a sentence or two, smaller for a long answer. */
private fun wordsSize(length: Int): Pair<TextUnit, TextUnit> =
    when {
        length <= 90 -> 32.sp to 38.sp
        length <= 180 -> 26.sp to 32.sp
        length <= 420 -> 21.sp to 28.sp
        else -> 18.sp to 26.sp
    }

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun Latest(turn: Turn, page: androidx.compose.ui.unit.Dp, stage: ModeStage, role: LayerRole, handlers: TalkHandlers) {
    val answer = turn.answer
    val (size, height) = wordsSize(answer.length)
    val report = turn.reportable
    Column(Modifier.fillMaxWidth().heightIn(min = page)) {
        turn.question?.let {
            Text(
                it.text,
                fontSize = 16.sp,
                lineHeight = 22.sp,
                color = Paper.dim,
                textAlign = TextAlign.Center,
                maxLines = 4,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.fillMaxWidth().padding(top = 14.dp).block(stage, role, 3),
            )
        }
        val paragraphs = answer.split(Regex("\n\\s*\n")).filter { it.isNotBlank() }
        paragraphs.forEachIndexed { index, paragraph ->
            Text(
                answerText(paragraph.trim(), Paper.down, null),
                fontSize = size,
                lineHeight = height,
                fontWeight = FontWeight.SemiBold,
                letterSpacing = (-0.02).em,
                color = Paper.ink,
                modifier =
                    Modifier
                        .fillMaxWidth()
                        .padding(top = if (index == 0) 16.dp else 12.dp)
                        .block(stage, role, 4 + index.coerceAtMost(3))
                        .then(if (report != null) Modifier.combinedClickable(onClick = {}, onLongClick = { handlers.onReport(report) }, onLongClickLabel = "Report this answer") else Modifier),
            )
        }
        if (report != null) {
            Text(
                "⋮",
                fontSize = 18.sp,
                color = Color(0xFFC4C4CA),
                modifier =
                    Modifier
                        .align(Alignment.End)
                        .block(stage, role, 4 + paragraphs.size.coerceAtMost(4))
                        .clip(RoundedCornerShape(12.dp))
                        .clickable(onClickLabel = "Report this answer") { handlers.onReport(report) }
                        .padding(horizontal = 10.dp, vertical = 4.dp),
            )
        }
        Gap(12.dp)
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun Earlier(turn: Turn, handlers: TalkHandlers, modifier: Modifier) {
    val report = turn.reportable
    Column(modifier.fillMaxWidth().padding(vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        turn.question?.let { Text(it.text, fontSize = 14.sp, lineHeight = 20.sp, color = Paper.dim) }
        if (turn.answer.isNotBlank()) {
            Text(
                answerText(turn.answer, Paper.down, null),
                fontSize = 17.sp,
                lineHeight = 25.sp,
                color = Paper.soft,
                modifier = if (report != null) Modifier.combinedClickable(onClick = {}, onLongClick = { handlers.onReport(report) }, onLongClickLabel = "Report this answer") else Modifier,
            )
        }
    }
}

/** An empty conversation: the greeting and the day, and Now (or a hint). */
@Composable
private fun Greeting(now: List<Now.Card>, handlers: TalkHandlers, modifier: Modifier) {
    Column(modifier.fillMaxWidth().padding(top = 18.dp)) {
        Text("Good ${Now.partOfDay(LocalTime.now().hour)}.", fontSize = 32.sp, lineHeight = 38.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.02).em, color = Paper.ink)
        Gap(6.dp)
        Text(LocalDate.now().format(DateTimeFormatter.ofPattern("EEEE, d MMMM")), fontSize = 16.sp, color = Paper.dim)
        Gap(22.dp)
        if (now.isEmpty()) {
            Text("Ask in your own words, in any language. Try “kal ka calendar batao”.", fontSize = 15.sp, lineHeight = 21.sp, color = Paper.dim)
        } else {
            for (card in now) {
                Column(
                    Modifier
                        .fillMaxWidth()
                        .then(if (card.opens == Now.Opens.DROP) Modifier.clickable(onClick = handlers.onDrop) else Modifier)
                        .padding(vertical = 10.dp),
                ) {
                    Box(Modifier.fillMaxWidth().height(1.dp).background(Paper.line))
                    Gap(10.dp)
                    Text(card.label.uppercase(), fontSize = 11.sp, letterSpacing = 0.1.em, color = Paper.dim)
                    Text(card.value, fontSize = 16.sp, color = Paper.ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(card.detail, fontSize = 13.sp, color = Paper.dim, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
        }
    }
}

/** What Ira is working on: a thin moving line, the step, and the tools and seconds so far. */
@Composable
private fun Running(view: TalkView, modifier: Modifier) {
    val ui = view.ui
    var now by remember { mutableDoubleStateOf(nowMs()) }
    LaunchedEffect(ui.askedAt) {
        while (true) {
            now = nowMs()
            delay(1000)
        }
    }
    val seconds = ui.askedAt?.let { ((now - it) / 1000).toInt() } ?: 0
    Column(modifier.fillMaxWidth()) {
        BusyLine(Paper.ink, Paper.line)
        Row(Modifier.fillMaxWidth().padding(vertical = 13.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(stepWords(ui), fontSize = 15.sp, color = Paper.ink, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            HGap(12.dp)
            Text(runningWords(ui, seconds), fontSize = 15.sp, color = Paper.dim, maxLines = 1)
        }
    }
}

/** An approval as one line: Yes and No; or, for a PIN, the PIN and Confirm (the same flow as ever). */
@Composable
private fun Approval(approval: ApprovalView, modifier: Modifier) {
    val card = approval.card
    var pin by remember(card.id) { mutableStateOf("") }
    Column(modifier.fillMaxWidth()) {
        Box(Modifier.fillMaxWidth().height(1.dp).background(Paper.line))
        if (!card.needsPin) {
            Row(Modifier.fillMaxWidth().padding(top = 12.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(card.summary, fontSize = 15.sp, lineHeight = 21.sp, fontWeight = FontWeight.Medium, color = Paper.ink, modifier = Modifier.weight(1f))
                HGap(10.dp)
                ModeButton("Yes", approval.onYes, Paper.ink, Color.White, enabled = card.canApprove && !approval.busy)
                HGap(8.dp)
                ModeButton("No", approval.onNo, Color.White, Paper.ink, border = Paper.edge, enabled = !approval.busy)
            }
        } else {
            Text(card.summary, fontSize = 15.sp, lineHeight = 21.sp, fontWeight = FontWeight.Medium, color = Paper.ink, modifier = Modifier.padding(top = 12.dp))
            approval.onFingerprint?.let {
                ModeButton("Approve with fingerprint", it, Paper.ink, Color.White, enabled = !approval.busy, modifier = Modifier.padding(top = 10.dp))
            }
            Row(Modifier.fillMaxWidth().padding(top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                PinField(pin, { pin = it }, Paper.ink, Paper.edge, Paper.dim, modifier = Modifier.weight(1f))
                HGap(8.dp)
                ModeButton(
                    if (approval.busy) "Checking..." else "Confirm",
                    {
                        val typed = pin
                        pin = ""
                        approval.onPin(typed)
                    },
                    Paper.ink,
                    Color.White,
                    enabled = !approval.busy && pin.length >= 4,
                )
            }
            Row(Modifier.fillMaxWidth().padding(top = 4.dp, bottom = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("Type your action PIN. Never say a PIN aloud.", fontSize = 12.sp, color = Paper.dim, modifier = Modifier.weight(1f))
                Text("Not now", fontSize = 14.sp, fontWeight = FontWeight.Medium, color = Paper.soft, modifier = Modifier.clip(RoundedCornerShape(6.dp)).clickable(onClick = approval.onDismiss).padding(6.dp))
            }
        }
        approval.outcome?.let { Text(it, fontSize = 14.sp, color = Paper.alert, modifier = Modifier.padding(bottom = 6.dp)) }
    }
}

/** What a confirmed action did, once, with OK. */
@Composable
private fun Result(title: String, detail: String?, onClose: () -> Unit, modifier: Modifier) {
    Column(modifier.fillMaxWidth()) {
        Box(Modifier.fillMaxWidth().height(1.dp).background(Paper.line))
        Row(Modifier.fillMaxWidth().padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(title, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = Paper.ink)
                detail?.let { Text(it, fontSize = 14.sp, color = Paper.dim) }
            }
            HGap(10.dp)
            ModeButton("OK", onClose, Color.White, Paper.ink, border = Paper.edge, height = 38.dp, size = 14.sp)
        }
    }
}

/** An urgent alert in Sukoon (the design's rules screen): large, warm, and it offers Market mode. */
@Composable
private fun Urgent(event: DeviceFrame.Event, stage: ModeStage, role: LayerRole, handlers: TalkHandlers) {
    val words = event.title.ifBlank { event.text }
    val more = event.text.takeIf { event.title.isNotBlank() && it.isNotBlank() }
    Column(Modifier.fillMaxSize().padding(horizontal = 26.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        val feed = event.feed
        val label = if (feed != null) "${feed.category} · ${feed.section} · ${Feed.stamp(feed.at)} IST" else "Urgent · ${clock(event.at)}"
        Text(label, fontSize = 16.sp, color = if (feed != null) Paper.alert else Paper.dim, modifier = Modifier.padding(top = 14.dp).block(stage, role, 3))
        Text(
            answerText(words, Paper.alert, null),
            fontSize = 30.sp,
            lineHeight = 36.sp,
            fontWeight = FontWeight.SemiBold,
            letterSpacing = (-0.02).em,
            color = Paper.ink,
            textAlign = TextAlign.Center,
            modifier = Modifier.padding(top = 10.dp).block(stage, role, 4),
        )
        more?.let { Text(it, fontSize = 17.sp, lineHeight = 24.sp, color = Paper.dim, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 12.dp).block(stage, role, 5)) }
        Gap(30.dp)
        // A Market item offers Market mode; any other feed item opens where it is.
        if (feed != null && feed.category != "Market") {
            ModeButton("Dekho", handlers.onUrgentOpen, Paper.alert, Color.White, height = 56.dp, size = 17.sp, modifier = Modifier.fillMaxWidth().block(stage, role, 6))
        } else {
            ModeButton("Market mode kholo", handlers.onUrgentMarket, Paper.alert, Color.White, height = 56.dp, size = 17.sp, modifier = Modifier.fillMaxWidth().block(stage, role, 6))
        }
        Gap(12.dp)
        ModeButton("Theek hai", handlers.onUrgentOk, Color.White, Paper.ink, border = Paper.edge, height = 56.dp, size = 17.sp, modifier = Modifier.fillMaxWidth().block(stage, role, 7))
    }
}

/** A mode suggestion: Ira asks in large words; Haan, Abhi nahi, and Roz khud karo when offered. */
@Composable
private fun Suggestion(suggestion: Modes.Suggestion, stage: ModeStage, role: LayerRole, handlers: TalkHandlers) {
    Column(Modifier.fillMaxSize().padding(horizontal = 26.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Text("${clock(null)} · ${LocalDate.now().format(DateTimeFormatter.ofPattern("EEEE"))}", fontSize = 16.sp, color = Paper.dim, modifier = Modifier.padding(top = 14.dp).block(stage, role, 3))
        Text(
            suggestion.text,
            fontSize = 30.sp,
            lineHeight = 36.sp,
            fontWeight = FontWeight.SemiBold,
            letterSpacing = (-0.02).em,
            color = Paper.ink,
            textAlign = TextAlign.Center,
            modifier = Modifier.padding(top = 10.dp).block(stage, role, 4),
        )
        Gap(30.dp)
        ModeButton("Haan", { handlers.onSuggestion(true, false) }, Paper.ink, Color.White, height = 56.dp, size = 17.sp, modifier = Modifier.fillMaxWidth().block(stage, role, 5))
        Gap(12.dp)
        ModeButton("Abhi nahi", { handlers.onSuggestion(false, false) }, Color.White, Paper.ink, border = Paper.edge, height = 56.dp, size = 17.sp, modifier = Modifier.fillMaxWidth().block(stage, role, 6))
        if (suggestion.daily) {
            Text(
                "Roz khud karo",
                fontSize = 15.sp,
                color = Paper.dim,
                modifier = Modifier.padding(top = 14.dp).clip(RoundedCornerShape(8.dp)).clickable { handlers.onSuggestion(true, true) }.padding(8.dp).block(stage, role, 7),
            )
        }
    }
}

/** The microphone gave nothing for 3 s: say so, and where to look. */
@Composable
fun SilentMicNote(input: String, color: Color, handlers: TalkHandlers, font: androidx.compose.ui.text.font.FontFamily? = null) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(
            "Ira hears nothing from $input. Check that Ira may use the microphone (Settings → Apps → Ira → Permissions), and that microphone access is on.",
            fontSize = 15.sp,
            lineHeight = 22.sp,
            color = color,
            fontFamily = font,
            fontStyle = FontStyle.Normal,
        )
        Text("Open Ira's settings", fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = color, fontFamily = font, modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable(onClick = handlers.onOpenAppSettings).padding(vertical = 6.dp))
    }
}
