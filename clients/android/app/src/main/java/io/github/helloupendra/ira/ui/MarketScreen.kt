package io.github.helloupendra.ira.ui

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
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
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import io.github.helloupendra.ira.core.DeviceFrame
import io.github.helloupendra.ira.core.Feed
import io.github.helloupendra.ira.core.IraMode
import io.github.helloupendra.ira.core.Market
import io.github.helloupendra.ira.core.Modes
import io.github.helloupendra.ira.device.LinkState
import io.github.helloupendra.ira.modes.ModeKeeper
import io.github.helloupendra.ira.voice.nowMs
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlinx.coroutines.delay

/** Figures that line up: tabular digits. */
private val Figures = TextStyle(fontFeatureSettings = "tnum")

/** Market's colours (the design's Halo). */
private object Halo {
    val ink = Color(0xFFDFF3FF)
    val dim = Color(0xFF7F9BB5)
    val cyan = Color(0xFF6EE7FF)
    val amber = Color(0xFFFFC46B)
    val up = Color(0xFF5FF0B0)
    val down = Color(0xFFFF8B8B)
    val glass = Brush.verticalGradient(listOf(Color(0x1782BEFF), Color(0x0982BEFF)))
    val glassEdge = Color(0x2E8CC8FF)
    val warm = Brush.verticalGradient(listOf(Color(0x1FFFC46B), Color(0x08FFC46B)))
    val warmEdge = Color(0x8CFFC46B)
    val hot = Brush.verticalGradient(listOf(Color(0x24FF8B8B), Color(0x0AFF8B8B)))
    val hotEdge = Color(0x99FF8B8B)
    val button = Color(0x4D8CC8FF)
}

/**
 * Market: a ring of light with the indices pinned round it (NIFTY, BANK, SENSEX, and GIFT
 * Nifty when the feed has it), the question and a one-line answer, then an approval and what
 * is running as glass cards. Prices come only from the market feed.
 */
@Composable
fun MarketLayer(stage: ModeStage, role: LayerRole, view: TalkView, handlers: TalkHandlers) {
    val scroll = rememberScrollState()
    Column(Modifier.fillMaxSize().padding(horizontal = 18.dp)) {
        if (view.feed != null) {
            // With a feed: the categories across the top, and the market's chip under them.
            CategoryBar(IraMode.MARKET, view, handlers, Modifier.bleed(18.dp).block(stage, role, 0))
            Box(Modifier.fillMaxWidth().height(28.dp).padding(start = 18.dp).block(stage, role, 0), contentAlignment = Alignment.CenterStart) { Chip(view.market, view.link) }
        } else {
            Row(Modifier.fillMaxWidth().height(48.dp).padding(start = 18.dp).block(stage, role, 0), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.weight(1f)) { Chip(view.market, view.link) }
                NavIcons(view, handlers, Halo.dim)
            }
        }
        Box(Modifier.fillMaxWidth().height(264.dp)) {
            Box(Modifier.align(Alignment.Center)) { Dock(stage, IraMode.MARKET, 264.dp) }
            Corners(view.market, Modifier.fillMaxSize().block(stage, role, 1, move = false))
        }
        Column(Modifier.weight(1f).verticalScroll(scroll), horizontalAlignment = Alignment.CenterHorizontally) {
            var index = 2
            view.urgent?.let { Urgent(it, handlers, Modifier.block(stage, role, index++)) }
            view.suggestion?.let { Suggestion(it, handlers, Modifier.block(stage, role, index++)) }
            Words(view, handlers, stage, role, index)
            index += 2
            view.approval?.let { Approval(it, Modifier.block(stage, role, index++)) }
            if (view.approval == null) view.result?.let { (title, detail) -> Result(title, detail, handlers, Modifier.block(stage, role, index++)) }
            if (view.working) Running(view, handlers, Modifier.block(stage, role, index++))
            if (view.setup != null || view.window != null) Lines(view, handlers, Modifier.block(stage, role, index))
            Gap(10.dp)
        }
    }
}

/** The corner brackets of Market's screen, at the four corners of [modifier]'s area. */
@Composable
fun MarketBrackets(modifier: Modifier) {
    Canvas(modifier) {
        val s = 22.dp.toPx()
        val inset = 14.dp.toPx()
        val w = 1.dp.toPx()
        val c = Halo.cyan.copy(alpha = 0.45f)
        val l = inset
        val r = size.width - inset
        val t = 4.dp.toPx()
        val b = size.height - 4.dp.toPx()
        drawLine(c, Offset(l, t), Offset(l + s, t), w)
        drawLine(c, Offset(l, t), Offset(l, t + s), w)
        drawLine(c, Offset(r, t), Offset(r - s, t), w)
        drawLine(c, Offset(r, t), Offset(r, t + s), w)
        drawLine(c, Offset(l, b), Offset(l + s, b), w)
        drawLine(c, Offset(l, b), Offset(l, b - s), w)
        drawLine(c, Offset(r, b), Offset(r - s, b), w)
        drawLine(c, Offset(r, b), Offset(r, b - s), w)
    }
}

/** Above the ring: "LIVE" while the open market's prices are live, else the feed's chip. Never "closed". */
@Composable
private fun Chip(market: ModeKeeper.MarketRead, link: LinkState) {
    val feed = (market as? ModeKeeper.MarketRead.Feed)?.feed ?: (market as? ModeKeeper.MarketRead.Down)?.last
    val words = feed?.let { Market.chip(it) }
    val live = feed != null && market is ModeKeeper.MarketRead.Feed && feed.open && feed.indices.any { it.live }
    Row(verticalAlignment = Alignment.CenterVertically) {
        if (live) {
            val pulse by rememberInfiniteTransition(label = "live").animateFloat(1f, 0.35f, infiniteRepeatable(tween(900), RepeatMode.Reverse), label = "pulse")
            Box(Modifier.alpha(pulse)) { Dot(Halo.up) }
            HGap(7.dp)
        }
        val text =
            when {
                market is ModeKeeper.MarketRead.Down && feed != null -> listOfNotNull(words, "feed not answering").joinToString(" · ")
                market is ModeKeeper.MarketRead.Down -> "Market feed not answering"
                market is ModeKeeper.MarketRead.NotSetUp -> "No market feed on your Ira"
                else -> words
            }
        text?.let { Label(it, if (live) Halo.up else Halo.dim) }
        if (link !is LinkState.Connected) Label(if (text == null) "phone tools off" else " · tools off", Halo.dim)
    }
}

@Composable
private fun Label(text: String, color: Color, modifier: Modifier = Modifier) =
    Text(text.uppercase(Locale.ROOT), color = color, fontSize = 11.5.sp, letterSpacing = 0.12.em, fontFamily = IraMono, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = modifier)

/** The four corners round the ring. A corner the feed says nothing about stays empty. */
@Composable
private fun Corners(market: ModeKeeper.MarketRead, modifier: Modifier) {
    val feed = (market as? ModeKeeper.MarketRead.Feed)?.feed ?: (market as? ModeKeeper.MarketRead.Down)?.last
    val corners = feed?.let { Market.corners(it) } ?: listOf(null, null, null, null)
    val stale = market !is ModeKeeper.MarketRead.Feed
    Box(modifier.padding(horizontal = 2.dp).alpha(if (stale) 0.55f else 1f)) {
        corners[0]?.let { Pin(it, Alignment.TopStart, Alignment.Start) }
        corners[1]?.let { Pin(it, Alignment.TopEnd, Alignment.End) }
        corners[2]?.let { Pin(it, Alignment.BottomStart, Alignment.Start) }
        corners[3]?.let { Pin(it, Alignment.BottomEnd, Alignment.End) }
    }
}

@Composable
private fun BoxScope.Pin(corner: Market.Corner, at: Alignment, align: Alignment.Horizontal) {
    Column(Modifier.align(at), horizontalAlignment = align) {
        Label(corner.label, Halo.dim)
        Text(corner.price, color = Color.White, fontSize = 19.sp, fontWeight = FontWeight.SemiBold, style = Figures, maxLines = 1)
        Text(
            corner.change,
            color = when (corner.direction) {
                -1 -> Halo.down
                1 -> Halo.up
                else -> Halo.dim
            },
            fontSize = 12.sp,
            fontFamily = IraMono,
            maxLines = 1,
        )
    }
}

/** The question, small, and Ira's answer in one line of numbers first (it wraps when longer). */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun Words(view: TalkView, handlers: TalkHandlers, stage: ModeStage, role: LayerRole, index: Int) {
    val ui = view.ui
    val latest = view.latest
    val caption = ui.caption.takeIf { it.isNotBlank() && view.listening }
    val requester = remember { BringIntoViewRequester() }
    LaunchedEffect(latest?.key, caption != null) { requester.bringIntoView() }
    val state = voiceState(ui)
    Column(Modifier.fillMaxWidth().bringIntoViewRequester(requester), horizontalAlignment = Alignment.CenterHorizontally) {
        val asked = caption?.let { "“$it”" } ?: latest?.question?.text
        if (asked != null) {
            Text(
                asked,
                color = if (caption != null) Halo.ink else Halo.dim,
                fontSize = if (caption != null) 18.sp else 15.sp,
                lineHeight = if (caption != null) 24.sp else 20.sp,
                textAlign = TextAlign.Center,
                maxLines = 3,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(top = 10.dp).block(stage, role, index),
            )
        } else if (latest == null) {
            Text(
                LocalDate.now().format(DateTimeFormatter.ofPattern("EEEE, d MMMM")),
                color = Halo.dim,
                fontSize = 15.sp,
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(top = 10.dp).block(stage, role, index),
            )
        }
        if (state != null) {
            Row(Modifier.padding(top = 6.dp).block(stage, role, index), verticalAlignment = Alignment.CenterVertically) {
                Label(state, Halo.cyan)
                if (view.listening) {
                    Label("  ·  ", Halo.dim)
                    Label("Cancel", Halo.ink, Modifier.clip(RoundedCornerShape(6.dp)).clickable(onClick = handlers.onCancel).padding(4.dp))
                }
            }
        }
        if (ui.micSilent) {
            Box(Modifier.padding(top = 10.dp).block(stage, role, index + 1)) { SilentMicNote(ui.micName, Halo.amber, handlers) }
        } else if (caption == null) {
            latest?.answer?.takeIf { it.isNotBlank() }?.let { whole ->
                val report = latest.reportable
                val long = whole.length > 140
                // Market answers in one line: a short answer's paragraphs run on; a long one keeps its lines.
                val answer = whole.replace(Regex("""\s*\n\s*\n\s*"""), if (long) "\n" else " ")
                Text(
                    answerText(answer, Halo.down, Halo.up),
                    color = Halo.ink,
                    fontSize = if (long) 17.sp else 23.sp,
                    lineHeight = if (long) 25.sp else 29.sp,
                    fontWeight = if (long) FontWeight.Medium else FontWeight.SemiBold,
                    style = Figures,
                    letterSpacing = (-0.01).em,
                    textAlign = if (long) TextAlign.Start else TextAlign.Center,
                    modifier =
                        Modifier
                            .fillMaxWidth()
                            .padding(top = 8.dp)
                            .block(stage, role, index + 1)
                            .then(if (report != null) Modifier.combinedClickable(onClick = {}, onLongClick = { handlers.onReport(report) }, onLongClickLabel = "Report this answer") else Modifier),
                )
            }
        }
    }
}

@Composable
private fun Glass(modifier: Modifier, fill: Brush = Halo.glass, edge: Color = Halo.glassEdge, content: @Composable ColumnScope.() -> Unit) {
    val shape = RoundedCornerShape(18.dp)
    Column(modifier.fillMaxWidth().padding(top = 14.dp).clip(shape).background(fill).border(BorderStroke(1.dp, edge), shape).padding(horizontal = 16.dp, vertical = 15.dp), content = content)
}

@Composable
private fun CardLabel(text: String, color: Color, shield: Boolean = false) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        if (shield) {
            Canvas(Modifier.size(13.dp)) {
                val u = size.minDimension / 24f
                val path = androidx.compose.ui.graphics.Path().apply {
                    moveTo(12 * u, 3.5f * u)
                    lineTo(5 * u, 6 * u)
                    lineTo(5 * u, 11.5f * u)
                    cubicTo(5 * u, 15.8f * u, 7.9f * u, 18.9f * u, 12 * u, 20.5f * u)
                    cubicTo(16.1f * u, 18.9f * u, 19 * u, 15.8f * u, 19 * u, 11.5f * u)
                    lineTo(19 * u, 6 * u)
                    close()
                }
                drawPath(path, color, style = androidx.compose.ui.graphics.drawscope.Stroke(1.6f * u, cap = StrokeCap.Round))
            }
            HGap(7.dp)
        }
        Label(text, color)
    }
}

/** NEEDS YOUR YES: Yes in one tap (or "haan"); a PIN still asks for the PIN, as it always does. */
@Composable
private fun Approval(approval: ApprovalView, modifier: Modifier) {
    val card = approval.card
    var pin by remember(card.id) { mutableStateOf("") }
    Glass(modifier, Halo.warm, Halo.warmEdge) {
        CardLabel(if (card.needsPin) "Needs your PIN · never say it aloud" else "Needs your yes · tap or say “haan”", Halo.amber, shield = true)
        Text(card.summary, color = Halo.ink, fontSize = 20.sp, lineHeight = 26.sp, fontWeight = FontWeight.Medium, modifier = Modifier.padding(top = 9.dp))
        if (!card.needsPin) {
            Row(Modifier.fillMaxWidth().padding(top = 13.dp), verticalAlignment = Alignment.CenterVertically) {
                ModeButton("Yes", approval.onYes, Halo.amber, Color(0xFF1D1405), enabled = card.canApprove && !approval.busy)
                HGap(10.dp)
                ModeButton("No", approval.onNo, Color.Transparent, Halo.ink, border = Halo.button, enabled = !approval.busy)
                HGap(12.dp)
                Text(card.tool.replace('_', ' '), color = Halo.dim, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.End, modifier = Modifier.weight(1f))
            }
        } else {
            approval.onFingerprint?.let { ModeButton("Approve with fingerprint", it, Halo.amber, Color(0xFF1D1405), enabled = !approval.busy, modifier = Modifier.padding(top = 12.dp)) }
            Row(Modifier.fillMaxWidth().padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                PinField(pin, { pin = it }, Halo.ink, Halo.button, Halo.dim, modifier = Modifier.weight(1f))
                HGap(8.dp)
                ModeButton(
                    if (approval.busy) "Checking..." else "Confirm",
                    {
                        val typed = pin
                        pin = ""
                        approval.onPin(typed)
                    },
                    Halo.amber,
                    Color(0xFF1D1405),
                    enabled = !approval.busy && pin.length >= 4,
                )
            }
            Text("Not now", color = Halo.dim, fontSize = 14.sp, modifier = Modifier.padding(top = 8.dp).clip(RoundedCornerShape(6.dp)).clickable(onClick = approval.onDismiss).padding(4.dp))
        }
        approval.outcome?.let { Text(it, color = Halo.down, fontSize = 14.sp, modifier = Modifier.padding(top = 8.dp)) }
    }
}

@Composable
private fun Result(title: String, detail: String?, handlers: TalkHandlers, modifier: Modifier) {
    Glass(modifier) {
        CardLabel(if (title.startsWith("Done")) "Done" else "Result", Halo.up)
        Text(title, color = Halo.ink, fontSize = 17.sp, fontWeight = FontWeight.Medium, modifier = Modifier.padding(top = 8.dp))
        detail?.let { Text(it, color = Halo.dim, fontSize = 14.sp) }
        ModeButton("OK", handlers.onResultClose, Color.Transparent, Halo.ink, border = Halo.button, height = 38.dp, size = 14.sp, modifier = Modifier.padding(top = 10.dp))
    }
}

/** RUNNING: the answer on its way, a lit step for each tool done and one for the step now. */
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
    val pulse by rememberInfiniteTransition(label = "step").animateFloat(1f, 0.3f, infiniteRepeatable(tween(700), RepeatMode.Reverse), label = "pulse")
    Glass(modifier) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            CardLabel("Running · Ira", Halo.dim)
            Box(Modifier.weight(1f))
            Label("Stop", Halo.ink, Modifier.clip(RoundedCornerShape(6.dp)).clickable(onClick = handlers.onStop).padding(4.dp))
        }
        Text(stepWords(ui), color = Halo.ink, fontSize = 17.sp, fontWeight = FontWeight.Medium, modifier = Modifier.padding(top = 8.dp))
        Row(Modifier.fillMaxWidth().padding(top = 10.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(5.dp)) {
            repeat(ui.stepsDone.size.coerceAtMost(8)) { Box(Modifier.weight(1f).height(3.dp).clip(RoundedCornerShape(2.dp)).background(Halo.cyan)) }
            Box(Modifier.weight(1f).height(3.dp).clip(RoundedCornerShape(2.dp)).background(Halo.cyan.copy(alpha = 0.18f + 0.5f * pulse)))
            HGap(4.dp)
            runningWords(ui, seconds).takeIf { it.isNotBlank() }?.let { Text(it, color = Halo.cyan, fontSize = 12.5.sp, fontFamily = IraMono) }
        }
    }
}

/** An urgent alert, in Market's look. */
@Composable
private fun Urgent(event: DeviceFrame.Event, handlers: TalkHandlers, modifier: Modifier) {
    val feed = event.feed
    Glass(modifier, Halo.hot, Halo.hotEdge) {
        CardLabel(if (feed != null) "${feed.category} · ${feed.section} · ${Feed.stamp(feed.at)} IST" else "Urgent · ${clock(event.at)}", Halo.down, shield = true)
        Text(answerText(event.title.ifBlank { event.text }, Halo.down, Halo.up), color = Halo.ink, fontSize = 20.sp, lineHeight = 26.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 9.dp))
        if (event.title.isNotBlank() && event.text.isNotBlank()) Text(event.text, color = Halo.dim, fontSize = 15.sp, modifier = Modifier.padding(top = 4.dp))
        Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            if (feed != null) ModeButton("Dekho", handlers.onUrgentOpen, Halo.button, Halo.ink)
            ModeButton("Theek hai", handlers.onUrgentOk, Color.Transparent, Halo.ink, border = Halo.button)
        }
    }
}

/** A mode suggestion, or after the close the offer to step back. */
@Composable
private fun Suggestion(suggestion: Modes.Suggestion, handlers: TalkHandlers, modifier: Modifier) {
    Glass(modifier) {
        CardLabel("Mode · ${clock(null)}", Halo.dim)
        Text(suggestion.text, color = Halo.ink, fontSize = 20.sp, lineHeight = 26.sp, fontWeight = FontWeight.Medium, modifier = Modifier.padding(top = 9.dp))
        Row(Modifier.padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            ModeButton("Haan", { handlers.onSuggestion(true, false) }, Halo.cyan, Color(0xFF04121C))
            HGap(10.dp)
            ModeButton("Abhi nahi", { handlers.onSuggestion(false, false) }, Color.Transparent, Halo.ink, border = Halo.button)
        }
        if (suggestion.daily) {
            Text("Roz khud karo", color = Halo.dim, fontSize = 14.sp, modifier = Modifier.padding(top = 8.dp).clip(RoundedCornerShape(6.dp)).clickable { handlers.onSuggestion(true, true) }.padding(4.dp))
        }
    }
}

/** The setup checklist and the approval window, as two quiet lines. */
@Composable
private fun Lines(view: TalkView, handlers: TalkHandlers, modifier: Modifier) {
    Column(modifier.fillMaxWidth().padding(top = 14.dp)) {
        view.setup?.let { (done, all) ->
            Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).clickable(onClick = handlers.onSetup).padding(vertical = 8.dp, horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Label("Get Ira ready · $done of $all done", Halo.amber, Modifier.weight(1f))
                Label("Open ›", Halo.dim)
            }
        }
        view.window?.let {
            Row(Modifier.fillMaxWidth().padding(vertical = 6.dp, horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Label(it, Halo.up, Modifier.weight(1f))
                Label("Stop", Halo.ink, Modifier.clip(RoundedCornerShape(6.dp)).clickable(onClick = handlers.onWindowStop).padding(4.dp))
            }
        }
    }
}
