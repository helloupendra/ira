package io.github.helloupendra.ira.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.layout
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.helloupendra.ira.R
import io.github.helloupendra.ira.core.Feed
import io.github.helloupendra.ira.core.FeedText
import io.github.helloupendra.ira.core.IraMode
import io.github.helloupendra.ira.device.LinkState
import io.github.helloupendra.ira.feed.FeedKeeper
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/*
 * Your feed on the talk screen (the categories design, 30 Nov): three words across the top,
 * Chat and the person's categories, in place of the title. A category is a chat: one
 * timeline, the newest item at its foot beside the field where you ask Ira about it, the
 * older ones above. Sections are chips. A category and a mode are separate: each mode only
 * draws the feed in its own paper, ink and type. Every word, count and time comes from the
 * server; an item's text is drawn only from Telegram's allow-listed tags (FeedText).
 */

/** The feed as the talk screen shows it; absent when the person has no feed (404). */
@Immutable
class FeedView(val categories: List<Feed.Category>, val timeline: FeedKeeper.Timeline) {
    val place: Feed.Place?
        get() = timeline.place

    val category: Feed.Category?
        get() = place?.let { p -> categories.firstOrNull { it.name == p.category } }
}

/** How the feed looks in one mode. */
@Immutable
class FeedLook(
    val ink: Color,
    val soft: Color,
    val dim: Color,
    val line: Color,
    val accent: Color,
    val onAccent: Color,
    val up: Color,
    val down: Color,
    val warn: Color,
    val wash: Color,
    val menu: Color,
    val font: FontFamily?,
    val title: TextUnit,
    val side: Dp,
    /** Market: labels in capitals, spaced. */
    val caps: Boolean,
    /** Kaam: a terminal, in lower case. */
    val terminal: Boolean,
) {
    fun label(name: String): String =
        when {
            caps -> name.uppercase()
            terminal -> name.lowercase()
            else -> name
        }
}

fun feedLook(mode: IraMode): FeedLook =
    when (mode) {
        IraMode.SUKOON ->
            FeedLook(
                ink = Color(0xFF111113), soft = Color(0xFF6B6B72), dim = Color(0xFF9A9AA0), line = Color(0xFFECECEE),
                accent = Color(0xFF1F6F5C), onAccent = Color.White, up = Color(0xFF1F8A5B), down = Color(0xFFD64545),
                warn = Color(0xFF9A6512), wash = Color(0xFFFBECEA), menu = Color.White,
                font = null, title = 16.sp, side = 22.dp, caps = false, terminal = false,
            )
        IraMode.KAAM ->
            FeedLook(
                ink = Color(0xFFCFE3D4), soft = Color(0xFF8DA294), dim = Color(0xFF6F8577), line = Color(0xFF1F2B23),
                accent = Color(0xFF7EE787), onAccent = Color(0xFF0A0D0B), up = Color(0xFF7EE787), down = Color(0xFFFF7B72),
                warn = Color(0xFFF2C14E), wash = Color(0x1FFF7B72), menu = Color(0xFF121A14),
                font = IraMono, title = 14.sp, side = 14.dp, caps = false, terminal = true,
            )
        IraMode.MARKET ->
            FeedLook(
                ink = Color(0xFFDFF3FF), soft = Color(0xFF9DB6CC), dim = Color(0xFF7F9BB5), line = Color(0x2E8CC8FF),
                accent = Color(0xFF6EE7FF), onAccent = Color(0xFF04121C), up = Color(0xFF5FF0B0), down = Color(0xFFFF8B8B),
                warn = Color(0xFFFFC46B), wash = Color(0x24FF8B8B), menu = Color(0xFF0C1524),
                font = null, title = 16.sp, side = 20.dp, caps = true, terminal = false,
            )
    }

// The top: Chat, Market, GitHub.

/**
 * The words across the top: Chat, then the person's categories in the server's order, each
 * with its unread count (red while a high item waits); the screen's other places under ⋯.
 * When the device link is down, a quiet line says so: nothing new arrives meanwhile.
 */
@Composable
fun CategoryBar(mode: IraMode, view: TalkView, handlers: TalkHandlers, modifier: Modifier = Modifier) {
    val feed = view.feed ?: return
    val look = feedLook(mode)
    Column(modifier.fillMaxWidth()) {
        Row(Modifier.fillMaxWidth().height(48.dp).padding(start = look.side - 10.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Row(Modifier.weight(1f).horizontalScroll(rememberScrollState()), verticalAlignment = Alignment.CenterVertically) {
                CategoryWord(look, "Chat", 0, feed.place == null, 0, false) { handlers.onPlace(null) }
                feed.categories.forEachIndexed { index, category ->
                    CategoryWord(look, category.name, index + 1, feed.place?.category == category.name, Feed.badge(category.unread, category.high), category.high > 0) {
                        handlers.onPlace(Feed.Place(category.name))
                    }
                }
            }
            MoreMenu(view, handlers, look)
        }
        if (view.link !is LinkState.Connected) {
            Text(linkWords(view.ui, view.link), fontSize = 12.sp, color = look.dim, fontFamily = look.font, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(start = look.side, end = look.side, bottom = 4.dp))
        }
    }
}

@Composable
private fun CategoryWord(look: FeedLook, name: String, index: Int, selected: Boolean, count: Int, hot: Boolean, onClick: () -> Unit) {
    val said = if (count > 0) "$name, $count ${if (hot) "waiting" else "new"}" else name
    val tab =
        Modifier
            .clip(RoundedCornerShape(if (look.terminal) 4.dp else 8.dp))
            .clickable(onClick = onClick)
            .semantics(mergeDescendants = true) {
                role = Role.Tab
                this.selected = selected
                contentDescription = said
            }
    if (look.terminal) {
        Row(tab.background(if (selected) look.accent else Color.Transparent).padding(horizontal = 8.dp, vertical = 5.dp)) {
            Text("$index:${name.lowercase()}", color = if (selected) look.onAccent else look.dim, fontFamily = IraMono, fontSize = 14.sp, maxLines = 1)
            if (count > 0) Text((if (hot) "!" else "+") + count, color = if (selected) look.onAccent else if (hot) look.down else look.accent, fontFamily = IraMono, fontSize = 14.sp)
        }
        HGap(4.dp)
        return
    }
    Column(tab.width(IntrinsicSize.Max).padding(horizontal = 10.dp, vertical = 6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                look.label(name),
                fontSize = if (look.caps) 13.sp else 17.sp,
                letterSpacing = if (look.caps) 2.sp else 0.sp,
                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
                color = if (!selected) look.dim else if (look.caps) look.accent else look.ink,
                maxLines = 1,
            )
            if (count > 0) {
                HGap(6.dp)
                Badge(look, count, hot)
            }
        }
        Box(Modifier.padding(top = 4.dp).fillMaxWidth().height(2.dp).background(if (selected) look.accent else Color.Transparent))
    }
}

@Composable
private fun Badge(look: FeedLook, count: Int, hot: Boolean) {
    Box(
        Modifier.defaultMinSize(minWidth = 18.dp).height(18.dp).clip(RoundedCornerShape(9.dp)).background(if (hot) look.down else look.accent).padding(horizontal = 5.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(if (count > 99) "99+" else "$count", fontSize = 11.sp, fontWeight = FontWeight.SemiBold, color = if (hot) Color.White else look.onAccent)
    }
}

/** New, Drop, Skills and Settings, which the words across the top have no room for. */
@Composable
private fun MoreMenu(view: TalkView, handlers: TalkHandlers, look: FeedLook) {
    var open by remember { mutableStateOf(false) }
    Box {
        IconAction(R.drawable.ic_more, "More", { open = true }, tint = look.dim)
        DropdownMenu(expanded = open, onDismissRequest = { open = false }, containerColor = look.menu) {
            for ((icon, label, action) in navItems(view, handlers)) {
                DropdownMenuItem(
                    text = { Text(if (label == "New") "New conversation" else label, color = look.ink, fontFamily = look.font) },
                    leadingIcon = { Icon(painterResource(icon), contentDescription = null, tint = look.dim, modifier = Modifier.size(20.dp)) },
                    onClick = {
                        open = false
                        action()
                    },
                )
            }
        }
    }
}

// A category: its sections, what waits, and its timeline.

/** A category on the talk screen, in [mode]'s look: it takes the place of the mode's conversation. */
@Composable
fun FeedLayer(stage: ModeStage, role: LayerRole, mode: IraMode, view: TalkView, handlers: TalkHandlers) {
    val feed = view.feed ?: return
    val place = feed.place ?: return
    val look = feedLook(mode)
    val category = feed.category
    val list = rememberLazyListState()
    val scope = rememberCoroutineScope()
    var expanded by remember(place.category) { mutableStateOf(setOf<Long>()) }
    val entries = remember(feed.timeline) { entries(feed.timeline) }
    fun reveal(id: Long) {
        expanded = expanded + id
        val at = entries.indexOfFirst { it is ItemEntry && it.item.id == id }
        if (at >= 0) scope.launch { list.animateScrollToItem(at) }
    }
    Column(Modifier.fillMaxSize()) {
        CategoryBar(mode, view, handlers, Modifier.block(stage, role, 0))
        if (category != null && category.sections.isNotEmpty()) {
            SectionChips(look, category, place.section, { handlers.onPlace(Feed.Place(place.category, it)) }, Modifier.block(stage, role, 1))
        }
        category?.urgent?.takeIf { place.section == null || it.section == place.section }?.let { urgent ->
            Waiting(look, urgent, category.high - 1, onOpen = { reveal(urgent.id) }, onAck = { handlers.onAck(urgent.id) }, Modifier.block(stage, role, 2))
        }
        Box(Modifier.weight(1f).fillMaxWidth().block(stage, role, 3, move = false)) {
            Timeline(look, feed.timeline, entries, list, place.section == null, expanded, onToggle = { id -> expanded = if (id in expanded) expanded - id else expanded + id }, onCite = ::reveal, handlers)
        }
    }
}

@Composable
private fun SectionChips(look: FeedLook, category: Feed.Category, section: String?, onPick: (String?) -> Unit, modifier: Modifier) {
    Row(
        modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = look.side - 4.dp, vertical = 6.dp),
        horizontalArrangement = Arrangement.spacedBy(if (look.terminal) 2.dp else 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        SectionChip(look, "All", section == null, 0, false) { onPick(null) }
        for (s in category.sections) SectionChip(look, s.name, section == s.name, Feed.badge(s.unread, s.high), s.high > 0) { onPick(s.name) }
    }
}

@Composable
private fun SectionChip(look: FeedLook, name: String, selected: Boolean, count: Int, hot: Boolean, onClick: () -> Unit) {
    val words =
        buildAnnotatedString {
            append(if (look.terminal && selected) "[${look.label(name)}]" else look.label(name))
            if (count > 0) withStyle(SpanStyle(color = if (hot) look.down else if (selected && !look.terminal && !look.caps) Color.White else look.accent, fontWeight = FontWeight.SemiBold)) { append(if (look.terminal) ":$count" else "  $count") }
        }
    val chip =
        Modifier
            .clip(RoundedCornerShape(if (look.terminal) 4.dp else 999.dp))
            .clickable(onClick = onClick)
            .semantics(mergeDescendants = true) {
                role = Role.Tab
                this.selected = selected
                contentDescription = if (count > 0) "$name, $count ${if (hot) "waiting" else "new"}" else name
            }
    when {
        look.terminal ->
            Text(words, color = if (selected) look.accent else look.dim, fontFamily = IraMono, fontSize = 13.sp, maxLines = 1, modifier = chip.padding(horizontal = 6.dp, vertical = 6.dp))
        look.caps ->
            Column(chip.width(IntrinsicSize.Max).padding(horizontal = 8.dp, vertical = 6.dp)) {
                Text(words, color = if (selected) look.ink else look.dim, fontSize = 12.sp, letterSpacing = 1.6.sp, maxLines = 1)
                Box(Modifier.padding(top = 6.dp).fillMaxWidth().height(2.dp).background(if (selected) look.accent else Color.Transparent))
            }
        else ->
            Text(
                words,
                color = if (selected) Color.White else look.ink,
                fontSize = 15.sp,
                maxLines = 1,
                modifier =
                    chip
                        .background(if (selected) look.ink else Color.Transparent)
                        .border(BorderStroke(1.dp, if (selected) look.ink else look.line), RoundedCornerShape(999.dp))
                        .padding(horizontal = 14.dp, vertical = 7.dp),
            )
    }
}

/** The oldest high item not yet answered, above the timeline until someone answers it. */
@Composable
private fun Waiting(look: FeedLook, urgent: Feed.Urgent, more: Int, onOpen: () -> Unit, onAck: () -> Unit, modifier: Modifier) {
    Row(
        modifier
            .fillMaxWidth()
            .padding(horizontal = look.side - 10.dp, vertical = 4.dp)
            .clip(RoundedCornerShape(if (look.terminal) 4.dp else 12.dp))
            .background(look.wash)
            .clickable(onClick = onOpen)
            .padding(start = 12.dp, end = 2.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Dot(look.down, 7.dp)
        HGap(10.dp)
        Column(Modifier.weight(1f)) {
            val also = if (more > 0) " · $more more" else ""
            Text("${look.label("waiting")} · ${Feed.stamp(urgent.at)} IST · ${look.label(urgent.section)}$also", color = look.down, fontSize = 11.sp, fontFamily = IraMono, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(urgent.title, color = look.ink, fontSize = 14.sp, fontFamily = look.font, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Text(
            if (look.terminal) "theek hai" else "Theek hai",
            color = look.down,
            fontSize = 14.sp,
            fontWeight = FontWeight.SemiBold,
            fontFamily = look.font,
            modifier = Modifier.clip(RoundedCornerShape(8.dp)).clickable(onClick = onAck).padding(horizontal = 10.dp, vertical = 10.dp),
        )
    }
}

private sealed interface Entry {
    val key: String
}

private class ItemEntry(val item: Feed.Item) : Entry {
    override val key = "i${item.id}"
}

private class SaidEntry(val said: FeedKeeper.Exchange) : Entry {
    override val key = "s${said.key}"
}

private class NewLine(val count: Int) : Entry {
    override val key = "new"
}

/** The timeline, newest first: the items and the category's conversation by time, and the "new" line above the oldest unread item. */
private fun entries(timeline: FeedKeeper.Timeline): List<Entry> {
    val timed = ArrayList<Pair<Double, Entry>>()
    timeline.items.forEach { timed += it.at to ItemEntry(it) }
    timeline.said.forEach { timed += it.at to SaidEntry(it) }
    val out = timed.sortedByDescending { it.first }.mapTo(ArrayList()) { it.second }
    val unread = timeline.items.count { it.id in timeline.unread }
    if (unread > 0) {
        val oldest = out.indexOfLast { it is ItemEntry && it.item.id in timeline.unread }
        out.add(oldest + 1, NewLine(unread))
    }
    return out
}

@Composable
private fun Timeline(
    look: FeedLook,
    timeline: FeedKeeper.Timeline,
    entries: List<Entry>,
    list: androidx.compose.foundation.lazy.LazyListState,
    showSection: Boolean,
    expanded: Set<Long>,
    onToggle: (Long) -> Unit,
    onCite: (Long) -> Unit,
    handlers: TalkHandlers,
) {
    // "now" fades after a minute and a half: the clock that lets it.
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(timeline.arrived.size) {
        while (timeline.arrived.isNotEmpty()) {
            now = System.currentTimeMillis()
            delay(15_000)
        }
    }
    // The newest stays at the foot as items arrive, unless the person has scrolled up.
    val newest = entries.firstOrNull()?.key
    LaunchedEffect(newest) { if (newest != null && list.firstVisibleItemIndex <= 2) list.animateScrollToItem(0) }
    // Near the oldest shown: the page before it.
    val older by rememberUpdatedState(handlers.onOlder)
    LaunchedEffect(list) {
        snapshotFlow { list.layoutInfo.visibleItemsInfo.lastOrNull()?.index to list.layoutInfo.totalItemsCount }
            .collect { (last, total) -> if (last != null && total > 0 && last >= total - 3) older() }
    }
    if (entries.isEmpty() && !timeline.loading) {
        Column(Modifier.fillMaxSize().padding(horizontal = look.side), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
            Text(timeline.error ?: "Nothing has arrived yet.", color = look.dim, fontSize = 15.sp, fontFamily = look.font, textAlign = TextAlign.Center)
            if (timeline.error != null) Text("Try again", color = look.accent, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, fontFamily = look.font, modifier = Modifier.padding(top = 8.dp).clip(RoundedCornerShape(8.dp)).clickable(onClick = handlers.onRetry).padding(10.dp))
        }
        return
    }
    LazyColumn(state = list, reverseLayout = true, modifier = Modifier.fillMaxSize(), contentPadding = PaddingValues(top = 4.dp, bottom = 8.dp)) {
        items(entries, key = { it.key }) { entry ->
            when (entry) {
                is ItemEntry ->
                    ItemRow(
                        look,
                        entry.item,
                        Feed.fresh(entry.item, timeline.unread, timeline.arrived, now),
                        showSection,
                        open = entry.item.id in expanded,
                        onToggle = { onToggle(entry.item.id) },
                        // Answering twice is harmless: the button goes when the server has it.
                        onAck = { handlers.onAck(entry.item.id) },
                    )
                is SaidEntry -> SaidRow(look, entry.said, timeline.items, onCite)
                is NewLine -> NewRow(look, entry.count)
            }
        }
        item(key = "top") {
            when {
                timeline.loading -> BusyLine(look.accent, look.line, Modifier.padding(horizontal = look.side, vertical = 14.dp), height = 2.dp)
                timeline.error != null ->
                    Text(timeline.error, color = look.down, fontSize = 13.sp, fontFamily = look.font, modifier = Modifier.fillMaxWidth().clickable(onClick = handlers.onRetry).padding(horizontal = look.side, vertical = 12.dp))
                timeline.hasMore ->
                    Text(look.label("Older"), color = look.accent, fontSize = 14.sp, fontFamily = look.font, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth().clickable(onClick = handlers.onOlder).padding(12.dp))
                else -> Box(Modifier.height(4.dp))
            }
        }
    }
}

/** "2 NEW": where what the person had not seen begins. */
@Composable
private fun NewRow(look: FeedLook, count: Int) {
    Row(Modifier.fillMaxWidth().padding(horizontal = look.side, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.weight(1f).height(1.dp).background(look.accent.copy(alpha = 0.45f)))
        Text("  $count NEW  ", color = look.accent, fontSize = 12.sp, letterSpacing = 2.sp, fontWeight = FontWeight.SemiBold, fontFamily = IraMono)
        Box(Modifier.weight(1f).height(1.dp).background(look.accent.copy(alpha = 0.45f)))
    }
}

/**
 * One item, in one of five states: read (quiet), unread (a dot), just arrived ("now"),
 * warning (amber) and high (red, washed, and waiting for "Theek hai" until answered).
 * Its title shows; a tap opens the whole message.
 */
@Composable
private fun ItemRow(look: FeedLook, item: Feed.Item, fresh: Feed.Fresh, showSection: Boolean, open: Boolean, onToggle: () -> Unit, onAck: () -> Unit) {
    val high = item.severity == Feed.Severity.HIGH
    val warn = item.severity == Feed.Severity.WARN
    val waiting = item.waiting
    val titleColor =
        when {
            high -> look.down
            warn -> look.warn
            fresh == Feed.Fresh.READ -> look.soft
            else -> look.ink
        }
    Row(
        Modifier
            .fillMaxWidth()
            .background(if (waiting) look.wash else Color.Transparent)
            .clickable(onClickLabel = if (open) "Show the title only" else "Show the whole message", onClick = onToggle)
            .padding(start = look.side - 14.dp, end = look.side, top = 10.dp, bottom = 10.dp),
    ) {
        Box(Modifier.width(14.dp).padding(top = 6.dp), contentAlignment = Alignment.TopCenter) {
            when {
                waiting -> Dot(look.down)
                fresh != Feed.Fresh.READ -> Dot(look.accent)
            }
        }
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("${Feed.stamp(item.at)} IST", color = if (fresh == Feed.Fresh.ARRIVED) look.accent else look.dim, fontSize = 12.sp, fontFamily = IraMono, maxLines = 1)
                if (showSection) Text("  ${look.label(item.section)}", color = if (high) look.down else look.soft, fontSize = 12.sp, fontFamily = IraMono, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                if (fresh == Feed.Fresh.ARRIVED) Text("  • ${look.label("now")}", color = look.accent, fontSize = 12.sp, fontFamily = IraMono, maxLines = 1)
                if (high || warn) Text("  ${look.label(if (high) "High" else "Warn")}", color = if (high) look.down else look.warn, fontSize = 12.sp, fontFamily = IraMono, fontWeight = FontWeight.SemiBold, maxLines = 1)
            }
            if (open && item.text.isNotBlank()) {
                Text(feedMessage(item.text, look), color = look.ink, fontSize = look.title, lineHeight = look.title * 1.4f, fontFamily = look.font, modifier = Modifier.padding(top = 4.dp))
            } else {
                val mark = if (look.terminal && high) "!! " else if (look.terminal && warn) "! " else ""
                Text(
                    mark + item.title,
                    color = titleColor,
                    fontSize = look.title,
                    lineHeight = look.title * 1.35f,
                    fontWeight = if (high || fresh != Feed.Fresh.READ) FontWeight.Medium else FontWeight.Normal,
                    fontFamily = look.font,
                    maxLines = if (open) Int.MAX_VALUE else 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(top = 3.dp),
                )
                if (open && item.body.isNotBlank()) Text(item.body, color = look.soft, fontSize = look.title * 0.9f, lineHeight = look.title * 1.3f, fontFamily = look.font, modifier = Modifier.padding(top = 4.dp))
            }
            if (waiting) {
                ModeButton(
                    if (look.terminal) "theek hai" else "Theek hai",
                    onAck,
                    fill = Color.Transparent,
                    textColor = look.down,
                    border = look.down.copy(alpha = 0.55f),
                    height = 36.dp,
                    size = 14.sp,
                    font = look.font,
                    shape = RoundedCornerShape(if (look.terminal) 4.dp else 999.dp),
                    modifier = Modifier.padding(top = 8.dp),
                )
            }
        }
    }
}

/** A question asked here, or Ira's answer with the items it used (a tap shows the item). */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SaidRow(look: FeedLook, said: FeedKeeper.Exchange, items: List<Feed.Item>, onCite: (Long) -> Unit) {
    Column(Modifier.fillMaxWidth().padding(horizontal = look.side, vertical = 8.dp)) {
        if (said.mine) {
            when {
                look.terminal ->
                    Row {
                        Text("> ", color = look.accent, fontFamily = IraMono, fontSize = 14.sp)
                        Text(said.text, color = look.ink, fontFamily = IraMono, fontSize = 14.sp)
                    }
                look.caps ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("YOU", color = look.dim, fontSize = 11.sp, letterSpacing = 1.6.sp)
                        HGap(12.dp)
                        Text(said.text, color = look.soft, fontSize = 15.sp)
                    }
                else ->
                    Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.CenterEnd) {
                        Text(
                            said.text,
                            color = look.ink,
                            fontSize = 16.sp,
                            modifier = Modifier.padding(start = 48.dp).clip(RoundedCornerShape(18.dp)).border(BorderStroke(1.dp, look.line), RoundedCornerShape(18.dp)).padding(horizontal = 14.dp, vertical = 9.dp),
                        )
                    }
            }
            return@Column
        }
        if (said.text.isBlank() && said.streaming) {
            BusyLine(look.accent, look.line, Modifier.padding(vertical = 10.dp).width(120.dp), height = 2.dp)
            return@Column
        }
        Text(
            answerText(said.text, look.down, look.up),
            color = look.ink,
            fontSize = if (look.terminal) 14.sp else 17.sp,
            lineHeight = if (look.terminal) 21.sp else 24.sp,
            fontFamily = look.font,
            fontWeight = if (look.caps) FontWeight.Medium else FontWeight.Normal,
        )
        val cites = said.cites
        if (!cites.isNullOrEmpty()) {
            FlowRow(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(look.label(if (cites.size == 1) "from 1 item" else "from ${cites.size} items"), color = look.dim, fontSize = 12.sp, fontFamily = look.font, modifier = Modifier.padding(vertical = 6.dp))
                for (id in cites) {
                    val item = items.firstOrNull { it.id == id }
                    val label = item?.let { "${Feed.stamp(it.at)} · ${look.label(it.section)}" } ?: "#$id"
                    Text(
                        label,
                        color = look.soft,
                        fontSize = 12.sp,
                        fontFamily = IraMono,
                        modifier =
                            Modifier
                                .clip(RoundedCornerShape(6.dp))
                                .border(BorderStroke(1.dp, look.line), RoundedCornerShape(6.dp))
                                .clickable(enabled = item != null, onClickLabel = "Show this item") { onCite(id) }
                                .padding(horizontal = 8.dp, vertical = 5.dp),
                    )
                }
            }
        }
    }
}

/** An item's whole message, from Telegram's allow-listed tags only; links open only http, https and mailto. */
fun feedMessage(text: String, look: FeedLook): AnnotatedString =
    buildAnnotatedString {
        for (run in FeedText.runs(text.trim())) {
            val decoration =
                when {
                    run.underline && run.strike -> TextDecoration.combine(listOf(TextDecoration.Underline, TextDecoration.LineThrough))
                    run.underline -> TextDecoration.Underline
                    run.strike -> TextDecoration.LineThrough
                    else -> null
                }
            val style =
                SpanStyle(
                    fontWeight = if (run.bold) FontWeight.SemiBold else null,
                    fontStyle = if (run.italic) FontStyle.Italic else null,
                    textDecoration = decoration,
                    fontFamily = if (run.code) FontFamily.Monospace else null,
                    color = if (run.quote) look.soft else Color.Unspecified,
                )
            val link = run.link
            if (link != null) {
                withLink(LinkAnnotation.Url(link, TextLinkStyles(SpanStyle(color = look.accent, textDecoration = TextDecoration.Underline)))) { withStyle(style) { append(run.text) } }
            } else {
                withStyle(style) { append(run.text) }
            }
        }
    }

/**
 * Out to the screen's edges through a parent's side padding of [x]: the words across the top
 * stand in the same place in Chat (inside a mode's padded column) and in a category.
 */
fun Modifier.bleed(x: Dp): Modifier =
    layout { measurable, constraints ->
        val extra = x.roundToPx() * 2
        val wide = constraints.copy(minWidth = constraints.minWidth + extra, maxWidth = constraints.maxWidth + extra)
        val placeable = measurable.measure(wide)
        layout(placeable.width - extra, placeable.height) { placeable.place(-x.roundToPx(), 0) }
    }

// The field, in a category.

/**
 * Inside a category, Ira's object rests at the end of the field, where you ask: the same
 * object, and still the tap to talk. It holds every mode's dock while it is there.
 */
@Composable
fun FieldObject(stage: ModeStage, label: String, onClick: () -> Unit) {
    Box(
        Modifier.size(42.dp).clip(CircleShape).clickable(onClick = onClick).semantics { contentDescription = label },
        contentAlignment = Alignment.Center,
    ) {
        Box(
            Modifier.size(30.dp).onGloballyPositioned { at ->
                val bounds = at.boundsInRoot()
                for (mode in IraMode.entries) stage.dock(mode, bounds)
            },
        )
    }
    DisposableEffect(stage) { onDispose { stage.forgetDocks() } }
}

/** The ask field's words inside a category: "Ask about Market…". */
fun askAbout(mode: IraMode, place: Feed.Place): String {
    val where = place.section?.let { "${place.category} · $it" } ?: place.category
    return if (mode == IraMode.KAAM) "ask about ${where.lowercase()}…" else "Ask about $where…"
}
