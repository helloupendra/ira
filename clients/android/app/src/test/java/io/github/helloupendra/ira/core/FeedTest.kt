package io.github.helloupendra.ira.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The feed against what the Ira server really sends: the JSON in src/test/resources/feed was
 * written by the server's own code (its routes and its device frames), not by hand.
 */
class FeedTest {
    private fun fixture(name: String): String = javaClass.getResource("/feed/$name")!!.readText()

    private val categories = Feed.categories(fixture("categories.json"))!!
    private val items = Feed.items(fixture("items.json"))!!

    // Parsing.

    @Test
    fun `the categories come in the server's order, with their counts and what waits`() {
        assertEquals(listOf("Market", "GitHub"), categories.map { it.name })
        val market = categories[0]
        assertEquals(4, market.count)
        assertEquals(4, market.unread)
        assertEquals(1, market.high)
        assertEquals("feed-market", market.conversationId)
        assertEquals(listOf("Trades", "Risk", "System"), market.sections.map { it.name })
        assertEquals(Feed.Section("Risk", 1, 1796018460.0, 4, 1, 1), market.sections[1])
        assertEquals(Feed.Urgent(4, 1796018460.0, "Risk", "Strategy stopped · Desk B · BANKNIFTY"), market.urgent)
        assertNull(categories[1].urgent)
    }

    @Test
    fun `items come newest first with their title, body, text and severity`() {
        assertEquals(listOf(4L, 3L, 2L, 1L), items.map { it.id })
        val high = items[0]
        assertEquals("Risk", high.section)
        assertEquals("Strategy stopped · Desk B · BANKNIFTY", high.title)
        assertEquals("Reason: Stop loss hit", high.body)
        assertTrue(high.text.startsWith("🛑 <b>Strategy stopped</b>"))
        assertEquals(Feed.Severity.HIGH, high.severity)
        assertTrue(high.waiting)
        assertEquals(1796018460.0, high.at, 0.0)
        assertFalse(items[1].waiting)
        // A page that is full says so.
        assertEquals(2, Feed.items(parseObject(fixture("items-page.json"))!!["items"].toString())!!.size)
    }

    @Test
    fun `the device frames of the feed are understood`() {
        val high = DeviceProtocol.parse(fixture("feed-frame-high.json")) as DeviceFrame.FeedItem
        assertEquals(6L, high.item.id)
        assertEquals("Kill switch activated", high.item.title)
        assertEquals(Feed.Deliver.NOW, high.deliver)
        assertEquals(3, high.unread!!.unread)
        assertEquals(Feed.Tally(2, 1), high.unread.sections["Risk"])
        assertEquals(6L, high.unread.urgent!!.id)

        val info = DeviceProtocol.parse(fixture("feed-frame-info.json")) as DeviceFrame.FeedItem
        assertEquals("Patterns", info.item.section)
        assertEquals(Feed.Severity.INFO, info.item.severity)

        val read = DeviceProtocol.parse(fixture("feed_read-frame.json")) as DeviceFrame.FeedRead
        assertEquals("Market", read.counts.category)
        assertEquals(Feed.Tally(0, 0), read.counts.sections["Trades"])

        val ack = DeviceProtocol.parse(fixture("feed_ack-frame.json")) as DeviceFrame.FeedAck
        assertEquals(4L, ack.id)
        assertEquals(0, ack.counts!!.high)
        assertNull(ack.counts.urgent)

        // What the routes answer has the same counts as the frames.
        assertEquals(read.counts, Feed.counts(parseObject(fixture("read-answer.json"))!!))
        assertEquals(ack.counts, Feed.counts(parseObject(fixture("ack-answer.json"))!!))
    }

    @Test
    fun `a frame missing its parts is not a feed frame`() {
        assertTrue(DeviceProtocol.parse("""{"type": "feed", "deliver": "now"}""") is DeviceFrame.Unknown)
        assertTrue(DeviceProtocol.parse("""{"type": "feed", "item": {"id": 1, "category": "Market"}}""") is DeviceFrame.Unknown)
        assertTrue(DeviceProtocol.parse("""{"type": "feed_read", "unread": 0}""") is DeviceFrame.Unknown)
        assertTrue(DeviceProtocol.parse("""{"type": "feed_ack", "category": "Market"}""") is DeviceFrame.Unknown)
    }

    @Test
    fun `how loudly an item arrives, also from a server that does not say`() {
        val frame = """{"type": "feed", "item": {"id": 9, "category": "GitHub", "section": "CI", "text": "x", "severity": "%s", "at": 1.0}%s}"""
        fun deliver(severity: String, extra: String) = (DeviceProtocol.parse(frame.format(severity, extra)) as DeviceFrame.FeedItem).deliver
        assertEquals(Feed.Deliver.BATCH, deliver("info", """, "deliver": "batch""""))
        assertEquals(Feed.Deliver.QUIET, deliver("info", """, "deliver": "quiet""""))
        assertEquals(Feed.Deliver.QUIET, deliver("info", ""))
        assertEquals(Feed.Deliver.NOW, deliver("high", ""))
        assertEquals(Feed.Deliver.QUIET, deliver("warn", """, "deliver": "shout""""))
    }

    @Test
    fun `an item from a server too old to send a title gets one, as the server makes it`() {
        val item = Feed.item(parseObject("""{"id": 1, "category": "Market", "section": "Trades", "text": "✅ <b>Desk A</b> · NIFTY - 1 leg closed\n\n<b>Closed</b>\n  <b>BUY</b> NIFTY 25700 PE", "at": 1.0}""")!!)!!
        assertEquals("Desk A · NIFTY - 1 leg closed", item.title)
        assertEquals("Closed\nBUY NIFTY 25700 PE", item.body)
        assertEquals(Feed.Severity.INFO, item.severity)
        assertFalse(item.acked)
        assertEquals("Stop" to "", Feed.titleBody("\n\n🔴🔴 <b>Stop</b>"))
        assertEquals("" to "", Feed.titleBody("<b></b>"))
        assertEquals("ट्रेड बंद" to "दूसरी पंक्ति", Feed.titleBody("ट्रेड बंद\nदूसरी पंक्ति"))
        val (title, body) = Feed.titleBody("x".repeat(300) + "\n" + "y".repeat(900))
        assertEquals(120, title.length)
        assertTrue(title.endsWith("…"))
        assertEquals(600, body.length)
    }

    // The routes.

    @Test
    fun `the items route names the place, pages before the oldest shown, and encodes names`() {
        assertEquals("/v1/me/feed?category=Market&limit=50", Feed.itemsPath(Feed.Place("Market")))
        assertEquals("/v1/me/feed?category=GitHub&section=Pull%20requests&limit=50", Feed.itemsPath(Feed.Place("GitHub", "Pull requests")))
        assertEquals("/v1/me/feed?category=Market&before=1796017680&before_id=3&limit=50", Feed.itemsPath(Feed.Place("Market"), items[1]))
        val odd = items[1].copy(at = 1796017680.25)
        assertEquals("/v1/me/feed?category=A%20%26%20B&before=1796017680.25&before_id=3&limit=50", Feed.itemsPath(Feed.Place("A & B"), odd))
        assertEquals("/v1/me/feed/42/ack", Feed.ackPath(42))
        assertEquals("/v1/conversations/feed-market", Feed.conversationPath("feed-market"))
    }

    @Test
    fun `a read mark names the category, the section when only it was read, and the newest id`() {
        val all = parseObject(Feed.ReadMark("Market", null, 4).body())!!
        assertEquals("Market", all.string("category"))
        assertNull(all["section"])
        assertEquals(4L, all.long("upto_id"))
        val one = parseObject(Feed.ReadMark("Market", "Risk", 4).body())!!
        assertEquals("Risk", one.string("section"))
    }

    @Test
    fun `asking from inside a category says which, and the answer names the items it used`() {
        val body = parseObject(AskStream.categoryBody("aaj kitne trades hue?", Feed.Place("Market", "Trades")))!!
        assertEquals("aaj kitne trades hue?", body.string("text"))
        assertEquals("Market", body.string("category"))
        assertEquals("Trades", body.string("section"))
        assertNull(body["conversation_id"])
        assertNull(parseObject(AskStream.categoryBody("x", Feed.Place("Market")))!!["section"])
        val done = AskStream.parseLine("""data: {"type": "done", "text": "Do trades.", "model": "m", "conversation_id": "feed-market", "message_id": 7, "cites": [3, 1]}""") as AskStream.Event.Done
        assertEquals(listOf(3L, 1L), done.cites)
        assertNull((AskStream.parseLine("""data: {"type": "done", "text": "x", "conversation_id": "c"}""") as AskStream.Event.Done).cites)
    }

    @Test
    fun `a category's conversation keeps the questions and answers, not the tools' rounds`() {
        val said =
            Feed.conversation(
                """[
                {"id": 1, "at": 10.0, "role": "user", "content": "aaj kitne trades hue?", "tool_calls": []},
                {"id": 2, "at": 11.0, "role": "assistant", "content": null, "tool_calls": [{"id": "c", "name": "feed_read", "arguments": "{}"}]},
                {"id": 3, "at": 12.0, "role": "tool", "content": "{\"items\": []}", "tool_calls": []},
                {"id": 4, "at": 13.0, "role": "assistant", "content": "Do trades.", "tool_calls": []}
                ]""",
            )
        assertEquals(listOf(Feed.Said(1, 10.0, true, "aaj kitne trades hue?"), Feed.Said(4, 13.0, false, "Do trades.")), said)
        assertEquals(emptyList<Feed.Said>(), Feed.conversation("""{"detail": "no such conversation"}"""))
    }

    // How the counts change.

    @Test
    fun `opening a category reads it all, opening a section reads only that section`() {
        val all = Feed.readMark(categories, Feed.Place("Market"))
        assertEquals(Feed.ReadMark("Market", null, 4), all)
        val read = Feed.markedRead(categories, Feed.Place("Market"))
        assertEquals(0, read[0].unread)
        assertTrue(read[0].sections.all { it.unread == 0 })
        // High is answered, never read away.
        assertEquals(1, read[0].high)
        // Nothing unread: nothing to send.
        assertNull(Feed.readMark(read, Feed.Place("Market")))
        // Another category is not touched.
        assertEquals(categories[1], read[1])

        assertEquals(Feed.ReadMark("Market", "Trades", 3), Feed.readMark(categories, Feed.Place("Market", "Trades")))
        val trades = Feed.markedRead(categories, Feed.Place("Market", "Trades"))
        assertEquals(listOf(0, 1, 1), trades[0].sections.map { it.unread })
        assertEquals(2, trades[0].unread)
        assertNull(Feed.readMark(categories, Feed.Place("Nowhere")))
    }

    @Test
    fun `a read or an answer on another device sets the counts here`() {
        val read = (DeviceProtocol.parse(fixture("feed_read-frame.json")) as DeviceFrame.FeedRead).counts
        val after = Feed.counted(categories, read)!!
        assertEquals(read.unread, after[0].unread)
        assertEquals(0, after[0].sections.first { it.name == "Trades" }.unread)
        assertEquals(categories[1], after[1])
        val ack = (DeviceProtocol.parse(fixture("feed_ack-frame.json")) as DeviceFrame.FeedAck).counts!!
        val answered = Feed.counted(after, ack)!!
        assertEquals(0, answered[0].high)
        assertNull(answered[0].urgent)
        // A category or a section not known here: read the categories again.
        assertNull(Feed.counted(categories, read.copy(category = "Elsewhere")))
        assertNull(Feed.counted(categories, read.copy(sections = read.sections + ("Briefs" to Feed.Tally(1, 0)))))
    }

    @Test
    fun `a new item is counted where it belongs, and the frame's counts win`() {
        val frame = DeviceProtocol.parse(fixture("feed-frame-high.json")) as DeviceFrame.FeedItem
        val pushed = Feed.pushed(categories, frame.item, frame.unread)
        assertTrue(pushed.known)
        val market = pushed.categories[0]
        assertEquals(5, market.count)
        assertEquals(6L, market.lastId)
        assertEquals(frame.unread!!.unread, market.unread)
        assertEquals(6L, market.urgent!!.id)
        assertEquals(2, market.sections.first { it.name == "Risk" }.count)

        // Without the server's counts, a fair guess: one more unread, and high waits.
        val guessed = Feed.pushed(categories, frame.item, null).categories[0]
        assertEquals(5, guessed.unread)
        assertEquals(2, guessed.high)
        assertEquals(4L, guessed.urgent!!.id) // the oldest still waiting stays the line

        // A section or a category not seen before is added, and asks for the server's order.
        val fresh = frame.item.copy(category = "Home", section = "Doorbell", severity = Feed.Severity.INFO)
        val added = Feed.pushed(categories, fresh, null)
        assertFalse(added.known)
        assertEquals(listOf("Market", "GitHub", "Home"), added.categories.map { it.name })
        assertEquals(1, added.categories[2].unread)
        assertFalse(Feed.pushed(categories, frame.item.copy(section = "Briefs"), null).known)
    }

    @Test
    fun `which items were unread, by the server's mark in each section`() {
        assertEquals(setOf(1L, 2L, 3L, 4L), Feed.unreadIds(items, categories[0]))
        val trades = categories[0].copy(sections = categories[0].sections.map { if (it.name == "Trades") it.copy(unread = 1) else it.copy(unread = 0) })
        // In Trades only the newest one is unread.
        assertEquals(setOf(3L), Feed.unreadIds(items, trades))
        assertEquals(emptySet<Long>(), Feed.unreadIds(items, categories[1]))
    }

    @Test
    fun `items stay newest first and once each, an answered copy wins`() {
        val older = Feed.items(fixture("items.json"))!!.drop(2)
        val newer = items.take(2)
        assertEquals(listOf(4L, 3L, 2L, 1L), Feed.merged(older, newer).map { it.id })
        val acked = items[0].copy(acked = true)
        val merged = Feed.merged(items, listOf(acked))
        assertEquals(4, merged.size)
        assertTrue(merged[0].acked)
        // Same time: the higher id first.
        val twin = items[1].copy(id = 9)
        assertEquals(listOf(9L, 3L), Feed.merged(listOf(items[1]), listOf(twin)).map { it.id })
        assertFalse(Feed.answered(items, 4)[0].waiting)
        assertEquals(items.drop(1), Feed.answered(items, 4).drop(1))
    }

    @Test
    fun `an item fits a place by its category and section`() {
        assertTrue(Feed.fits(items[0], Feed.Place("Market")))
        assertTrue(Feed.fits(items[0], Feed.Place("Market", "Risk")))
        assertFalse(Feed.fits(items[0], Feed.Place("Market", "Trades")))
        assertFalse(Feed.fits(items[0], Feed.Place("GitHub")))
    }

    // How an item looks.

    @Test
    fun `an item is read, unread, or just arrived for a minute and a half`() {
        val item = items[1]
        val now = 1_000_000L
        assertEquals(Feed.Fresh.READ, Feed.fresh(item, emptySet(), emptyMap(), now))
        assertEquals(Feed.Fresh.UNREAD, Feed.fresh(item, setOf(item.id), emptyMap(), now))
        assertEquals(Feed.Fresh.ARRIVED, Feed.fresh(item, setOf(item.id), mapOf(item.id to now - 10_000), now))
        assertEquals(Feed.Fresh.UNREAD, Feed.fresh(item, setOf(item.id), mapOf(item.id to now - Feed.ARRIVED_MS), now))
        assertEquals(Feed.Fresh.READ, Feed.fresh(item, emptySet(), mapOf(item.id to now - Feed.ARRIVED_MS - 1), now))
    }

    @Test
    fun `the number by a name is what is unread, else what still waits`() {
        assertEquals(3, Feed.badge(3, 1))
        assertEquals(1, Feed.badge(0, 1))
        assertEquals(0, Feed.badge(0, 0))
    }

    @Test
    fun `times show in IST with their date, whatever the phone's zone`() {
        // 06:01 UTC is 11:31 in India.
        assertEquals("30 Nov 11:31", Feed.stamp(1796018460.0))
        // Past midnight in India while still the day before in UTC.
        assertEquals("1 Dec 00:10", Feed.stamp(1796064000.0))
    }

    // Notifications.

    @Test
    fun `deliver decides the notice, nothing while Ira is in front`() {
        val gate = BatchGate()
        val item = items[1]
        val high = items[0]
        assertEquals(FeedNotice.Decision.Alert(item, urgent = false), FeedNotice.decide(Feed.Deliver.NOW, item, 1, inFront = false, gate, 0))
        assertEquals(FeedNotice.Decision.Alert(high, urgent = true), FeedNotice.decide(Feed.Deliver.NOW, high, 1, inFront = false, gate, 0))
        assertEquals(FeedNotice.Decision.None, FeedNotice.decide(Feed.Deliver.QUIET, item, 1, inFront = false, gate, 0))
        assertEquals(FeedNotice.Decision.None, FeedNotice.decide(Feed.Deliver.NOW, high, 1, inFront = true, gate, 0))
        assertEquals(FeedNotice.Decision.Batch("Market", 4), FeedNotice.decide(Feed.Deliver.BATCH, item, 4, inFront = false, gate, 0))
    }

    @Test
    fun `batched items notify at most once in fifteen minutes per category, until it is read`() {
        val gate = BatchGate()
        val item = items[1]
        val github = item.copy(category = "GitHub")
        val minute = 60_000L
        assertTrue(FeedNotice.decide(Feed.Deliver.BATCH, item, 1, false, gate, 0) is FeedNotice.Decision.Batch)
        assertEquals(FeedNotice.Decision.None, FeedNotice.decide(Feed.Deliver.BATCH, item, 2, false, gate, 14 * minute))
        // Another category has its own window.
        assertTrue(FeedNotice.decide(Feed.Deliver.BATCH, github, 1, false, gate, 14 * minute) is FeedNotice.Decision.Batch)
        assertEquals(FeedNotice.Decision.Batch("Market", 3), FeedNotice.decide(Feed.Deliver.BATCH, item, 3, false, gate, 15 * minute))
        // Read: the next one may notify at once.
        gate.reset("Market")
        assertTrue(FeedNotice.decide(Feed.Deliver.BATCH, item, 1, false, gate, 15 * minute + 1) is FeedNotice.Decision.Batch)
        // A count is never shown as nothing.
        assertEquals(FeedNotice.Decision.Batch("GitHub", 1), FeedNotice.decide(Feed.Deliver.BATCH, github, 0, false, BatchGate(), 0))
        assertEquals("Market: 4 new", FeedNotice.batchLine("Market", 4))
    }

    @Test
    fun `a locked screen shows the category, the section and high, never the item's words`() {
        assertEquals("Market · Risk · high", FeedNotice.lockLine(items[0]))
        assertEquals("Market · Trades", FeedNotice.lockLine(items[1]))
        for (item in items) {
            val line = FeedNotice.lockLine(item)
            assertFalse(line.contains(item.title))
            for (word in item.body.split(' ', '\n').filter { it.length > 3 }) assertFalse(word, line.contains(word))
        }
    }

    @Test
    fun `everyone but the feed's owner hears 404, which hides the feed`() {
        val answer = parseObject(fixture("not-the-owner.json"))!!
        assertEquals(404, answer.int("status"))
        // A 404's body is not a list of categories.
        assertNull(Feed.categories(answer.obj("body").toString()))
        assertNotNull(Feed.categories("[]"))
    }
}
