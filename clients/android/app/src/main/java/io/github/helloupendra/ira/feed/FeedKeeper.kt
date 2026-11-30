package io.github.helloupendra.ira.feed

import android.os.Handler
import android.os.Looper
import io.github.helloupendra.ira.IraApp
import io.github.helloupendra.ira.core.AskStream
import io.github.helloupendra.ira.core.DeviceFrame
import io.github.helloupendra.ira.core.Feed
import io.github.helloupendra.ira.core.categoryBody
import io.github.helloupendra.ira.core.parseObject
import io.github.helloupendra.ira.net.IraLog
import io.github.helloupendra.ira.net.Net
import io.github.helloupendra.ira.tools.PhoneState
import java.io.IOException
import kotlin.concurrent.thread
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update

/**
 * This phone's side of the person's feed (`docs/api.md`, Your feed), on the main thread:
 *
 * - the categories and their counts, read from the server, and kept current by the device
 *   link's `feed`, `feed_read` and `feed_ack` frames; a server with no feed for this person
 *   answers 404, and then nothing of the feed shows anywhere in the app;
 * - the category on the talk screen (null: Chat), its items newest first, its conversation;
 * - read marks kept on the server: opening a category (or a section) reads it on every
 *   device, and an item that arrives while it is open is read at once;
 * - a high item waits for an answer ("Theek hai"), here, on the talk screen's urgent card
 *   and in its notification alike;
 * - asking Ira from inside a category, in that category's own conversation.
 *
 * Nothing it shows is logged: only what happened, and HTTP statuses.
 */
class FeedKeeper(private val app: IraApp) {
    /** One line of a category's conversation: the person's question, or Ira's answer and the items it used. */
    data class Exchange(val key: String, val at: Double, val mine: Boolean, val text: String, val cites: List<Long>? = null, val streaming: Boolean = false)

    /** What the talk screen shows while a category is open. */
    data class Timeline(
        /** The category and section on screen; null: Chat. */
        val place: Feed.Place? = null,
        /** Newest first. */
        val items: List<Feed.Item> = emptyList(),
        val loading: Boolean = false,
        val hasMore: Boolean = false,
        val error: String? = null,
        /** The items that were unread when the place was opened (it has been read since). */
        val unread: Set<Long> = emptySet(),
        /** Items that arrived while it was open, and when (ms). */
        val arrived: Map<Long, Long> = emptyMap(),
        /** The category's conversation, oldest first. */
        val said: List<Exchange> = emptyList(),
        val asking: Boolean = false,
    )

    private val main = Handler(Looper.getMainLooper())
    val notices = FeedNotifier(app)

    private val cats = MutableStateFlow<List<Feed.Category>?>(null)

    /** The person's categories as the server last said, in its order; null: no feed (or not known yet). */
    val categories: StateFlow<List<Feed.Category>?> = cats

    private val line = MutableStateFlow(Timeline())
    val timeline: StateFlow<Timeline> = line

    /** The counts when the place was opened: which items were unread. */
    private var snapshot: Feed.Category? = null
    private var generation = 0
    private var onScreen = false
    private var framed = false
    private var refreshing = false
    private var again = false
    private var asks = 0

    /** This person has a feed: the server said so, or a feed frame came. */
    val active: Boolean
        get() = cats.value != null || framed

    private fun paired(): Pair<String, String>? {
        val server = app.settings.server ?: return null
        val token = app.secrets.token() ?: return null
        return server.trimEnd('/') to token
    }

    /** Read the categories again (opening, coming back, a name not seen before). */
    fun refresh() {
        val (server, token) = paired() ?: return
        if (refreshing) {
            again = true
            return
        }
        refreshing = true
        thread(name = "ira-feed") {
            val reply =
                try {
                    Net.get(server + Feed.CATEGORIES_PATH, token)
                } catch (_: IOException) {
                    null
                }
            main.post {
                refreshing = false
                when (reply?.status) {
                    200 -> Feed.categories(reply.body)?.let(::took)
                    404 -> gone()
                    null -> Unit // offline: what we have stays
                    else -> IraLog.info("feed: categories answered ${reply.status}")
                }
                if (again) {
                    again = false
                    refresh()
                }
            }
        }
    }

    private fun took(list: List<Feed.Category>) {
        cats.value = list
        val here = line.value.place
        if (here != null && list.none { it.name == here.category }) {
            open(null)
        } else if (here != null) {
            if (snapshot == null) {
                // Opened before the counts were known (from a notification): which items were unread.
                val counts = list.firstOrNull { it.name == here.category }
                snapshot = counts
                if (counts != null) line.update { it.copy(unread = Feed.unreadIds(it.items, counts)) }
            }
            if (onScreen) read(here)
        }
        offerUrgent(list)
    }

    /** No feed for this person (404): nothing of it shows, and its notices go. */
    private fun gone() {
        if (cats.value != null || framed) IraLog.info("feed: none for this person")
        cats.value = null
        framed = false
        generation++
        snapshot = null
        line.value = Timeline()
        notices.clearAll()
    }

    /** Forget everything (the phone was unpaired, or paired with another Ira). */
    fun clear() = gone()

    /** The talk screen is in front ([visible]) or not: what is open there is read when it shows. */
    fun screen(visible: Boolean) {
        onScreen = visible
        if (visible) line.value.place?.let(::read)
    }

    /** Show [place] on the talk screen (null: Chat). Opening a category reads it, on every device. */
    fun open(place: Feed.Place?) {
        val now = line.value
        if (place == now.place) {
            if (place != null && onScreen) read(place)
            return
        }
        generation++
        if (place == null) {
            snapshot = null
            line.value = Timeline()
            return
        }
        snapshot = cats.value?.firstOrNull { it.name == place.category }
        // Another section of the same category keeps its conversation.
        val same = now.place?.category == place.category
        line.value = Timeline(place = place, loading = true, said = if (same) now.said else emptyList(), asking = same && now.asking)
        if (onScreen) read(place)
        load(place, older = false)
        if (!same) converse(place, snapshot?.conversationId)
    }

    /** The page of items before the oldest shown. */
    fun older() {
        val now = line.value
        val place = now.place ?: return
        if (now.loading || !now.hasMore) return
        load(place, older = true)
    }

    /** Try the place again after it failed to load. */
    fun retry() {
        val place = line.value.place ?: return
        if (!line.value.loading) load(place, older = line.value.items.isNotEmpty())
    }

    private fun load(place: Feed.Place, older: Boolean) {
        val (server, token) = paired() ?: return
        val mine = generation
        val before = if (older) line.value.items.lastOrNull() ?: return else null
        line.update { it.copy(loading = true, error = null) }
        thread(name = "ira-feed") {
            val reply =
                try {
                    Net.get(server + Feed.itemsPath(place, before), token)
                } catch (_: IOException) {
                    null
                }
            main.post {
                if (mine != generation) return@post // another place was opened meanwhile
                val rows = reply?.takeIf { it.status == 200 }?.let { Feed.items(it.body) }
                when {
                    rows != null -> {
                        val items = Feed.merged(line.value.items, rows)
                        val unread = snapshot?.let { Feed.unreadIds(items, it) } ?: emptySet()
                        // A full page may have more before it; one more ask finds out.
                        line.update { it.copy(items = items, loading = false, hasMore = rows.size >= Feed.PAGE, unread = unread) }
                    }
                    reply?.status == 404 -> gone()
                    else -> line.update { it.copy(loading = false, error = if (reply == null) OFFLINE else "Your Ira answered HTTP ${reply.status}. Try again.") }
                }
            }
        }
    }

    /** The category's conversation (404 until its first question). */
    private fun converse(place: Feed.Place, conversationId: String?) {
        conversationId ?: return
        val (server, token) = paired() ?: return
        thread(name = "ira-feed") {
            val reply =
                try {
                    Net.get(server + Feed.conversationPath(conversationId), token)
                } catch (_: IOException) {
                    null
                }
            val said = reply?.takeIf { it.status == 200 }?.let { Feed.conversation(it.body) } ?: return@thread
            main.post {
                if (line.value.place?.category != place.category) return@post
                val earlier = said.map { Exchange("m${it.id}", it.at, it.mine, it.text) }
                // What was asked here meanwhile stays after what the server had.
                line.update { now -> now.copy(said = earlier + now.said.filter { e -> e.key.startsWith("q") || e.key.startsWith("a") }) }
            }
        }
    }

    /** Read [place] up to its newest item, here at once and then on the server. */
    private fun read(place: Feed.Place) {
        val list = cats.value ?: return
        val mark = Feed.readMark(list, place) ?: return
        cats.value = Feed.markedRead(list, place)
        settled(place.category)
        val (server, token) = paired() ?: return
        thread(name = "ira-feed") {
            val reply =
                try {
                    Net.putJson(server + Feed.READ_PATH, token, mark.body())
                } catch (_: IOException) {
                    null
                }
            main.post {
                when (reply?.status) {
                    in 200..299 -> parseObject(reply!!.body)?.let { Feed.counts(it) }?.let(::counted)
                    404 -> gone()
                    else -> IraLog.info("feed: read mark not kept (${reply?.status ?: "offline"})")
                }
            }
        }
    }

    /** Answer a high item ("Theek hai"); [done] hears whether the server has it. */
    fun ack(id: Long, done: (Boolean) -> Unit = {}) {
        val (server, token) = paired() ?: return done(false)
        thread(name = "ira-feed") {
            val reply =
                try {
                    Net.putJson(server + Feed.ackPath(id), token, "{}")
                } catch (_: IOException) {
                    null
                }
            main.post {
                // 404: the item is not there any more (kept 30 days): nothing left to answer.
                val ok = reply != null && (reply.status in 200..299 || reply.status == 404)
                if (reply != null && ok) {
                    answered(id)
                    if (reply.status in 200..299) parseObject(reply.body)?.let { Feed.counts(it) }?.let(::counted)
                } else {
                    IraLog.info("feed: answer not kept (${reply?.status ?: "offline"})")
                }
                done(ok)
            }
        }
    }

    /** A feed frame from the device link. */
    fun onFrame(frame: DeviceFrame) {
        when (frame) {
            is DeviceFrame.FeedItem -> arrived(frame)
            is DeviceFrame.FeedRead -> counted(frame.counts)
            is DeviceFrame.FeedAck -> {
                answered(frame.id)
                frame.counts?.let(::counted)
            }
            else -> Unit
        }
    }

    private fun arrived(frame: DeviceFrame.FeedItem) {
        framed = true
        val item = frame.item
        val list = cats.value
        if (list == null) {
            refresh()
        } else {
            val pushed = Feed.pushed(list, item, frame.unread)
            cats.value = pushed.categories
            if (!pushed.known) refresh() // a new name: the server's order
        }
        val here = line.value.place
        if (here != null && Feed.fits(item, here)) {
            line.update { it.copy(items = Feed.merged(it.items, listOf(item)), arrived = it.arrived + (item.id to System.currentTimeMillis())) }
            if (onScreen) read(here)
        }
        // A high item breaks through in every mode, and waits for an answer.
        if (item.waiting) app.modes.onEvent(urgentEvent(item))
        val unread = cats.value?.firstOrNull { it.name == item.category }?.unread ?: 1
        notices.arrived(item, frame.deliver, unread, inFront = PhoneState.visible)
    }

    /** A category's counts from the server; a name not known here reads the categories again. */
    private fun counted(counts: Feed.Counts) {
        val list = cats.value ?: return refresh()
        val next = Feed.counted(list, counts) ?: return refresh()
        cats.value = next
        settled(counts.category)
    }

    /** All of [category] is read: its notifications go, but a high one waits for its answer. */
    private fun settled(category: String) {
        val now = cats.value?.firstOrNull { it.name == category } ?: return
        if (now.unread == 0) notices.read(category)
    }

    /** A high item was answered, here or elsewhere: it stops waiting everywhere on this phone. */
    private fun answered(id: Long) {
        line.update { it.copy(items = Feed.answered(it.items, id)) }
        app.modes.answered(id)
        notices.answered(id)
    }

    /** On opening: the oldest high item not yet answered waits on the talk screen, as it did when it came. */
    private fun offerUrgent(list: List<Feed.Category>) {
        if (app.modes.urgent.value != null) return
        val category = list.firstOrNull { it.urgent != null } ?: return
        val urgent = category.urgent ?: return
        val item = Feed.Item(urgent.id, category.name, urgent.section, urgent.title, "", "", Feed.Severity.HIGH, false, urgent.at, urgent.at)
        app.modes.onEvent(urgentEvent(item))
    }

    private fun urgentEvent(item: Feed.Item): DeviceFrame.Event =
        DeviceFrame.Event("feed_alert", item.title, item.body, urgent = true, at = item.at, feed = item)

    /**
     * Ask Ira from inside the open category: the question and her answer stay in that
     * category's conversation, with the items she used. [done] gets null once Ira has it,
     * else what went wrong (the screen keeps the text).
     */
    fun ask(text: String, done: (String?) -> Unit) {
        val clean = text.trim()
        if (clean.isEmpty()) return done(null)
        val place = line.value.place ?: return done("Open a category first.")
        val (server, token) = paired() ?: return done(NOT_PAIRED)
        if (line.value.asking) return done("Ira is still answering. Send it again when she finishes.")
        val n = ++asks
        val question = "q$n"
        val answer = "a$n"
        val at = System.currentTimeMillis() / 1000.0
        // The answer comes after the question, also when both have the same second.
        line.update { it.copy(asking = true, said = it.said + Exchange(question, at, true, clean) + Exchange(answer, at + 0.001, false, "", streaming = true)) }
        fun change(key: String, how: (Exchange) -> Exchange) = line.update { now -> now.copy(said = now.said.map { if (it.key == key) how(it) else it }) }
        thread(name = "ira-feed-ask") {
            var accepted = false
            val status =
                try {
                    Net.streamLines(server + AskStream.PATH, token, AskStream.categoryBody(clean, place), onCall = {}) { raw ->
                        val event = AskStream.parseLine(raw) ?: return@streamLines
                        main.post {
                            if (!accepted) {
                                accepted = true
                                done(null)
                            }
                            when (event) {
                                is AskStream.Event.Delta -> change(answer) { it.copy(text = it.text + event.text) }
                                is AskStream.Event.Tool -> change(answer) { it.copy(text = "") } // a lead-in before a tool is not the answer
                                is AskStream.Event.Error -> change(answer) { it.copy(text = "Ira could not answer just now: no model replied. Ask again in a moment.") }
                                is AskStream.Event.Done -> {
                                    change(answer) { it.copy(text = event.text.ifBlank { it.text }, cites = event.cites, streaming = false) }
                                    event.mode?.let { app.modes.told(it) } // a switch never changes the category on screen
                                }
                                else -> Unit
                            }
                        }
                    }
                } catch (_: IOException) {
                    -1
                }
            main.post {
                if (!accepted) {
                    // Nothing came back: the question goes from the screen, and stays in the field.
                    line.update { now -> now.copy(asking = false, said = now.said.filter { it.key != question && it.key != answer }) }
                    done(
                        when (status) {
                            -1 -> AskStream.OFFLINE
                            404 -> "Your Ira has no feed for you to ask about."
                            else -> AskStream.failure(status)
                        },
                    )
                } else {
                    line.update { now -> now.copy(asking = false) }
                    change(answer) { it.copy(streaming = false, text = it.text.ifBlank { "The answer was cut off: the connection to your Ira dropped. Ask again." }) }
                }
            }
        }
    }

    private companion object {
        const val NOT_PAIRED = "This phone is not paired with an Ira. Pair it from Settings."
        const val OFFLINE = "Could not reach your Ira. Check that the phone is online, then try again."
    }
}
