package io.github.helloupendra.ira.core

import java.math.BigDecimal
import java.net.URLEncoder
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.longOrNull

/**
 * Your feed (`docs/api.md`, Your feed): what the person's own systems send to Ira (a trading
 * desk's alerts, their GitHub activity), in categories (Market, GitHub) and sections inside
 * them (Trades, Risk, CI). Only the feed's owner has one; for everyone else every route
 * answers 404, and the app then shows no feed at all.
 *
 * Everything here is plain data and pure functions: the routes, the JSON the server sends,
 * and how the counts change when an item arrives, a category is read or a high item answered.
 */
object Feed {
    const val CATEGORIES_PATH = "/v1/me/feed/categories"
    const val ITEMS_PATH = "/v1/me/feed"
    const val READ_PATH = "/v1/me/feed/read"
    const val PAGE = 50

    fun ackPath(id: Long): String = "/v1/me/feed/$id/ack"

    fun conversationPath(id: String): String = "/v1/conversations/" + encode(id)

    enum class Severity(val wire: String) {
        INFO("info"),
        WARN("warn"),
        HIGH("high"),
        ;

        companion object {
            fun from(wire: String?): Severity = entries.firstOrNull { it.wire == wire } ?: INFO
        }
    }

    /**
     * How loudly an item arrives, decided by the server from the person's mode: `now` notifies,
     * `batch` is silent and grouped, `quiet` only counts. A server that does not say: a high
     * item now, anything else quiet.
     */
    enum class Deliver(val wire: String) {
        NOW("now"),
        BATCH("batch"),
        QUIET("quiet"),
        ;

        companion object {
            fun from(wire: String?, severity: Severity): Deliver =
                entries.firstOrNull { it.wire == wire } ?: if (severity == Severity.HIGH) NOW else QUIET
        }
    }

    /** One item. [title] and [body] are plain (made once on the server); [text] is as it was sent. */
    data class Item(
        val id: Long,
        val category: String,
        val section: String,
        val title: String,
        val body: String,
        val text: String,
        val severity: Severity,
        val acked: Boolean,
        val at: Double,
        val receivedAt: Double,
    ) {
        /** A high item nobody has answered yet: it waits for "Theek hai". */
        val waiting: Boolean
            get() = severity == Severity.HIGH && !acked
    }

    data class Section(val name: String, val count: Int, val lastAt: Double, val lastId: Long, val unread: Int, val high: Int)

    /** The oldest high item of a category not yet answered: the line under its name. */
    data class Urgent(val id: Long, val at: Double, val section: String, val title: String)

    data class Category(
        val name: String,
        val count: Int,
        val lastAt: Double,
        val lastId: Long,
        val unread: Int,
        val high: Int,
        val urgent: Urgent?,
        /** The category's own conversation, where asking from inside it goes. */
        val conversationId: String?,
        val sections: List<Section>,
    )

    data class Tally(val unread: Int, val high: Int)

    /** One category's counts, as `PUT .../read`, `PUT .../ack` and the live frames carry them. */
    data class Counts(val category: String, val unread: Int, val high: Int, val urgent: Urgent?, val sections: Map<String, Tally>)

    /** Where the person is: a category, and a section in it or all of them (null). */
    data class Place(val category: String, val section: String? = null)

    /** `PUT /v1/me/feed/read`: read up to [uptoId], in a category or one of its sections. */
    data class ReadMark(val category: String, val section: String?, val uptoId: Long) {
        fun body(): String =
            jsonText {
                put("category", JsonPrimitive(category))
                if (section != null) put("section", JsonPrimitive(section))
                put("upto_id", JsonPrimitive(uptoId))
            }
    }

    // What the server sends.

    fun item(m: JsonObject): Item? {
        val id = m.long("id") ?: return null
        val category = m.string("category")?.takeIf { it.isNotBlank() } ?: return null
        val section = m.string("section")?.takeIf { it.isNotBlank() } ?: return null
        val at = m.double("at") ?: return null
        val text = m.string("text").orEmpty()
        // A server from before titles: the first line of the text, without its tags.
        val made = if (m.string("title") == null) titleBody(text) else null
        return Item(
            id = id,
            category = category,
            section = section,
            title = m.string("title") ?: made!!.first,
            body = m.string("body") ?: made?.second.orEmpty(),
            text = text,
            severity = Severity.from(m.string("severity")),
            acked = m.bool("acked") == true,
            at = at,
            receivedAt = m.double("received_at") ?: at,
        )
    }

    fun items(body: String): List<Item>? = parseArray(body)?.mapNotNull { (it as? JsonObject)?.let(::item) }

    fun categories(body: String): List<Category>? = parseArray(body)?.mapNotNull { (it as? JsonObject)?.let(::category) }

    fun category(m: JsonObject): Category? {
        val name = m.string("name")?.takeIf { it.isNotBlank() } ?: return null
        val sections =
            m.array("sections")?.mapNotNull { element ->
                val s = element as? JsonObject ?: return@mapNotNull null
                val section = s.string("name")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                Section(section, s.int("count") ?: 0, s.double("last_at") ?: 0.0, s.long("last_id") ?: 0, s.int("unread") ?: 0, s.int("high") ?: 0)
            } ?: emptyList()
        return Category(
            name = name,
            count = m.int("count") ?: sections.sumOf { it.count },
            lastAt = m.double("last_at") ?: 0.0,
            lastId = m.long("last_id") ?: 0,
            unread = m.int("unread") ?: sections.sumOf { it.unread },
            high = m.int("high") ?: sections.sumOf { it.high },
            urgent = m.obj("urgent")?.let(::urgent),
            conversationId = m.string("conversation_id")?.takeIf { it.isNotBlank() },
            sections = sections,
        )
    }

    fun counts(m: JsonObject): Counts? {
        val category = m.string("category")?.takeIf { it.isNotBlank() } ?: return null
        val sections =
            m.obj("sections")?.entries?.mapNotNull { (name, value) ->
                val s = value as? JsonObject ?: return@mapNotNull null
                name to Tally(s.int("unread") ?: 0, s.int("high") ?: 0)
            }?.toMap() ?: emptyMap()
        return Counts(category, m.int("unread") ?: 0, m.int("high") ?: 0, m.obj("urgent")?.let(::urgent), sections)
    }

    private fun urgent(m: JsonObject): Urgent? {
        val id = m.long("id") ?: return null
        return Urgent(id, m.double("at") ?: 0.0, m.string("section").orEmpty(), m.string("title").orEmpty())
    }

    /** `GET /v1/me/feed` for [place], newest first; [before]: the oldest item shown, for the page before it. */
    fun itemsPath(place: Place, before: Item? = null, limit: Int = PAGE): String {
        val query = ArrayList<String>()
        query += "category=" + encode(place.category)
        place.section?.let { query += "section=" + encode(it) }
        if (before != null) {
            query += "before=" + BigDecimal.valueOf(before.at).toPlainString()
            query += "before_id=${before.id}"
        }
        query += "limit=$limit"
        return ITEMS_PATH + "?" + query.joinToString("&")
    }

    private fun encode(value: String): String = URLEncoder.encode(value, "UTF-8").replace("+", "%20")

    /**
     * One line of title and a short body from the text, as the server makes them: the tags and
     * one leading emoji go; the title is the first line with words in it (120 characters at
     * most), the body the lines after it (600 at most).
     */
    fun titleBody(text: String): Pair<String, String> {
        val lines = FeedText.plain(text).replace("\r\n", "\n").split("\n").map { it.trimEnd() }
        val at = lines.indexOfFirst { line -> line.any { it.isLetterOrDigit() } }
        if (at < 0) return "" to ""
        var title = lines[at].trim()
        var start = 0
        while (start < title.length && symbol(title.codePointAt(start))) start += Character.charCount(title.codePointAt(start))
        if (start > 0) title = title.substring(start).trim().ifEmpty { title }
        if (title.length > 120) title = title.take(119) + "…"
        var body = lines.drop(at + 1).joinToString("\n") { it.trim() }.trim().replace(Regex("\n{3,}"), "\n\n")
        if (body.length > 600) body = body.take(599) + "…"
        return title to body
    }

    /** An emoji's parts: the picture, its variation selector, a joiner, a skin tone (as the server has it). */
    private fun symbol(point: Int): Boolean =
        when (Character.getType(point).toByte()) {
            Character.OTHER_SYMBOL, Character.MODIFIER_SYMBOL, Character.FORMAT, Character.NON_SPACING_MARK -> true
            else -> point == 0xFE0F
        }

    // How the counts change.

    /** A category's counts from the server: null when the category or a section is new here (read them again). */
    fun counted(categories: List<Category>, counts: Counts): List<Category>? {
        val at = categories.indexOfFirst { it.name == counts.category }
        if (at < 0) return null
        val category = categories[at]
        if (counts.sections.keys.any { name -> category.sections.none { it.name == name } }) return null
        val sections = category.sections.map { s -> counts.sections[s.name]?.let { s.copy(unread = it.unread, high = it.high) } ?: s }
        return categories.toMutableList().also {
            it[at] = category.copy(unread = counts.unread, high = counts.high, urgent = counts.urgent, sections = sections)
        }
    }

    /** What a new item did to the counts; [known] is false when its category or section is new here. */
    data class Pushed(val categories: List<Category>, val known: Boolean)

    fun pushed(categories: List<Category>, item: Item, counts: Counts?): Pushed {
        val list = categories.toMutableList()
        var known = true
        var at = list.indexOfFirst { it.name == item.category }
        if (at < 0) {
            known = false
            list += Category(item.category, 0, 0.0, 0, 0, 0, null, null, emptyList())
            at = list.size - 1
        }
        var category = list[at]
        if (category.sections.none { it.name == item.section }) {
            known = false
            category = category.copy(sections = category.sections + Section(item.section, 0, 0.0, 0, 0, 0))
        }
        val high = if (item.waiting) 1 else 0
        val sections =
            category.sections.map { s ->
                if (s.name != item.section) s else s.copy(count = s.count + 1, lastAt = maxOf(s.lastAt, item.at), lastId = maxOf(s.lastId, item.id), unread = s.unread + 1, high = s.high + high)
            }
        list[at] =
            category.copy(
                count = category.count + 1,
                lastAt = maxOf(category.lastAt, item.at),
                lastId = maxOf(category.lastId, item.id),
                unread = category.unread + 1,
                high = category.high + high,
                urgent = category.urgent ?: if (item.waiting) Urgent(item.id, item.at, item.section, item.title) else null,
                sections = sections,
            )
        // The server's own counts, when the frame has them, win over the guess.
        val told = counts?.let { counted(list, it) }
        return Pushed(told ?: list, known)
    }

    /** What opening [place] marks read on the server: null when nothing there is unread. */
    fun readMark(categories: List<Category>, place: Place): ReadMark? {
        val category = categories.firstOrNull { it.name == place.category } ?: return null
        val scope = category.sections.filter { place.section == null || it.name == place.section }
        if (scope.none { it.unread > 0 }) return null
        val upto = scope.maxOf { it.lastId }
        if (upto <= 0) return null
        return ReadMark(category.name, place.section, upto)
    }

    /** The counts once [place] is read, before the server answers: its unread go to nothing. High stays. */
    fun markedRead(categories: List<Category>, place: Place): List<Category> =
        categories.map { category ->
            if (category.name != place.category) return@map category
            val sections = category.sections.map { if (place.section == null || it.name == place.section) it.copy(unread = 0) else it }
            category.copy(unread = sections.sumOf { it.unread }, sections = sections)
        }

    /**
     * Which of the [items] shown are unread, by the counts taken before they were marked read:
     * the server keeps one mark per section, by id, so in each section its newest `unread` are.
     */
    fun unreadIds(items: List<Item>, category: Category): Set<Long> {
        val out = HashSet<Long>()
        for ((name, mine) in items.filter { it.category == category.name }.groupBy { it.section }) {
            val count = category.sections.firstOrNull { it.name == name }?.unread ?: 0
            if (count > 0) mine.sortedByDescending { it.id }.take(count).mapTo(out) { it.id }
        }
        return out
    }

    /** Items newest first (by time, then id), each once; a later copy of an item (answered) wins. */
    fun merged(have: List<Item>, more: List<Item>): List<Item> {
        val byId = LinkedHashMap<Long, Item>()
        for (item in have) byId[item.id] = item
        for (item in more) byId[item.id] = item
        return byId.values.sortedWith(compareByDescending<Item> { it.at }.thenByDescending { it.id })
    }

    /** Whether [item] belongs on screen at [place]. */
    fun fits(item: Item, place: Place): Boolean = item.category == place.category && (place.section == null || item.section == place.section)

    /** An item answered (here or on another client): it stops waiting. */
    fun answered(items: List<Item>, id: Long): List<Item> = items.map { if (it.id == id && !it.acked) it.copy(acked = true) else it }

    /** The person's own words, or Ira's, in a category's conversation. */
    data class Said(val id: Long, val at: Double, val mine: Boolean, val text: String)

    /** `GET /v1/conversations/{id}`: the questions and answers, without the tools' rounds. */
    fun conversation(body: String): List<Said> =
        parseArray(body)?.mapNotNull { element ->
            val m = element as? JsonObject ?: return@mapNotNull null
            val role = m.string("role")
            val text = m.string("content")?.trim().orEmpty()
            if (role != "user" && role != "assistant" || text.isEmpty()) return@mapNotNull null
            Said(m.long("id") ?: return@mapNotNull null, m.double("at") ?: 0.0, role == "user", text)
        } ?: emptyList()

    private fun parseArray(text: String): JsonArray? =
        try {
            IraJson.parseToJsonElement(text) as? JsonArray
        } catch (_: Exception) {
            null
        }

    /** Item ids, as `cites` carries them. */
    fun ids(array: JsonArray?): List<Long>? = array?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> !p.isString }?.longOrNull }

    // How an item looks: five states.

    /** Read, unread, or arrived while the person had it open (for a minute and a half). */
    enum class Fresh { READ, UNREAD, ARRIVED }

    const val ARRIVED_MS = 90_000L

    fun fresh(item: Item, unread: Set<Long>, arrived: Map<Long, Long>, nowMs: Long): Fresh =
        when {
            arrived[item.id]?.let { nowMs - it < ARRIVED_MS } == true -> Fresh.ARRIVED
            item.id in unread -> Fresh.UNREAD
            else -> Fresh.READ
        }

    /** The desk keeps Indian time: every time in the feed is shown in IST, with its date. */
    val IST: ZoneId = ZoneId.of("Asia/Kolkata")
    private val STAMP = DateTimeFormatter.ofPattern("d MMM HH:mm", Locale.ENGLISH)

    /** "30 Nov 11:18" in IST. */
    fun stamp(at: Double): String = STAMP.format(Instant.ofEpochMilli((at * 1000).toLong()).atZone(IST))

    /** The number by a category or a section: its unread, or, when all is read, the high items still waiting. */
    fun badge(unread: Int, high: Int): Int = if (unread > 0) unread else high
}

/** The device frames of the feed (`docs/api.md`, Your feed), for the feed's owner only. */
object FeedFrames {
    fun parse(type: String?, m: JsonObject): DeviceFrame =
        when (type) {
            "feed" -> {
                val item = m.obj("item")?.let { Feed.item(it) }
                if (item == null) {
                    DeviceFrame.Unknown("a feed frame without its item")
                } else {
                    DeviceFrame.FeedItem(item, Feed.Deliver.from(m.string("deliver"), item.severity), m.obj("unread")?.let { Feed.counts(it) })
                }
            }
            "feed_read" -> Feed.counts(m)?.let { DeviceFrame.FeedRead(it) } ?: DeviceFrame.Unknown("a feed_read frame without its category")
            "feed_ack" -> {
                val id = m.long("id")
                if (id == null) DeviceFrame.Unknown("a feed_ack frame without its id") else DeviceFrame.FeedAck(id, Feed.counts(m))
            }
            else -> DeviceFrame.Unknown("unknown type '$type'")
        }
}

/**
 * When a feed item becomes a notification (`docs/api.md`: `deliver`). `now` notifies; `batch`
 * notifies at most once in fifteen minutes for a category, silently, with a count; `quiet`
 * only counts. While Ira is on screen nothing is posted: the item shows there, and a high one
 * as the urgent card. On a locked screen only the category, the section and "high" show.
 */
object FeedNotice {
    const val BATCH_MS = 15 * 60_000L

    sealed interface Decision {
        data object None : Decision

        /** Notify about [item]; [urgent] for a high one (a louder channel, Theek hai). */
        data class Alert(val item: Feed.Item, val urgent: Boolean) : Decision

        /** One silent notice for the category: "[count] new". */
        data class Batch(val category: String, val count: Int) : Decision
    }

    fun decide(deliver: Feed.Deliver, item: Feed.Item, unread: Int, inFront: Boolean, gate: BatchGate, nowMs: Long): Decision =
        when {
            inFront -> Decision.None
            deliver == Feed.Deliver.NOW -> Decision.Alert(item, urgent = item.severity == Feed.Severity.HIGH)
            deliver == Feed.Deliver.BATCH && gate.open(item.category, nowMs) -> Decision.Batch(item.category, maxOf(unread, 1))
            else -> Decision.None
        }

    /** What a locked screen may show of an item: "Market · Risk · high". */
    fun lockLine(item: Feed.Item): String = listOfNotNull(item.category, item.section, "high".takeIf { item.severity == Feed.Severity.HIGH }).joinToString(" · ")

    fun batchLine(category: String, count: Int): String = "$category: $count new"
}

/** At most one batched notice per category in fifteen minutes. Not thread-safe: the main thread. */
class BatchGate(private val windowMs: Long = FeedNotice.BATCH_MS) {
    private val last = HashMap<String, Long>()

    fun open(category: String, nowMs: Long): Boolean {
        val before = last[category]
        if (before != null && nowMs - before < windowMs) return false
        last[category] = nowMs
        return true
    }

    /** The category was read: the next batch may notify at once. */
    fun reset(category: String) {
        last.remove(category)
    }
}

/** The body for `POST /v1/ask/stream` asked from inside a category. */
fun AskStream.categoryBody(text: String, place: Feed.Place): String =
    buildJsonObject {
        put("text", JsonPrimitive(text))
        put("category", JsonPrimitive(place.category))
        place.section?.let { put("section", JsonPrimitive(it)) }
    }.toString()
