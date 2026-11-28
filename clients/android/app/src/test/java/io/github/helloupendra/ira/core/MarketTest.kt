package io.github.helloupendra.ira.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MarketTest {
    // The feed's shape from the contract; the numbers are a fixture.
    private val weekend =
        """{"state":"weekend","chip":"Fri close","sessionDate":"2026-11-27",
           "indices":[{"key":"NIFTY","name":"NIFTY 50","price":25607.2,"change":-277.3,"changePercent":-1.07,"live":false,"intraday":[1,2]},
                      {"key":"BANKNIFTY","name":"NIFTY BANK","price":63040.9,"change":-492.1,"changePercent":-0.78,"live":false},
                      {"key":"SENSEX","name":"SENSEX","price":83339.26,"change":null,"changePercent":null,"live":false}],
           "gift":null}"""

    @Test
    fun `the feed is read as it is sent`() {
        val feed = Market.parse(weekend)!!
        assertEquals("weekend", feed.state)
        assertFalse(feed.open)
        assertEquals("Fri close", feed.chip)
        assertEquals("2026-11-27", feed.sessionDate)
        assertEquals(3, feed.indices.size)
        assertEquals(25607.2, feed.index("NIFTY")!!.price!!, 0.0)
        assertEquals(-277.3, feed.index("nifty")!!.change!!, 0.0)
        assertNull(feed.index("SENSEX")!!.changePercent)
        assertNull(feed.gift)
        val open = Market.parse("""{"state":"open","chip":null,"indices":[{"key":"NIFTY","price":25714,"changePercent":0.42,"live":true}],"gift":{"name":"GIFT Nifty","price":25790.5,"changePercent":0.3,"live":true}}""")!!
        assertTrue(open.open)
        assertNull(open.chip)
        assertEquals("NIFTY", open.index("NIFTY")!!.name)
        assertEquals(Market.Gift("GIFT Nifty", 25790.5, 0.3, true), open.gift)
        // Not a feed: no indices.
        assertNull(Market.parse("""{"detail":"market feed not set up"}"""))
        assertNull(Market.parse("nope"))
    }

    @Test
    fun `asked every 3 s while open, every minute otherwise`() {
        assertEquals(3_000L, Market.pollMillis(Market.parse("""{"state":"open","indices":[]}""")))
        assertEquals(60_000L, Market.pollMillis(Market.parse(weekend)))
        assertEquals(60_000L, Market.pollMillis(null))
    }

    @Test
    fun `Indian digit grouping`() {
        assertEquals("25,607.20", Market.grouped(25607.2))
        assertEquals("1,25,607.20", Market.grouped(125607.2))
        assertEquals("12,34,567.00", Market.grouped(1234567.0))
        assertEquals("999.50", Market.grouped(999.5))
        assertEquals("25,607", Market.grouped(25607.2, 0))
        assertEquals("63,041", Market.grouped(63040.9, 0))
        assertEquals("1,000", Market.grouped(999.5, 0))
        assertEquals("−277.30", Market.grouped(-277.3))
        assertEquals("0.00", Market.grouped(0.0))
        assertEquals("—", Market.price(null))
    }

    @Test
    fun `changes carry their sign and arrow`() {
        assertEquals("▼1.07%", Market.arrowPercent(-1.07))
        assertEquals("▲0.42%", Market.arrowPercent(0.42))
        assertEquals("0.00%", Market.arrowPercent(0.001))
        assertEquals("—", Market.arrowPercent(null))
        assertEquals("−1.07%", Market.signedPercent(-1.07))
        assertEquals("+0.42%", Market.signedPercent(0.42))
        assertEquals(-1, Market.direction(-0.78))
        assertEquals(0, Market.direction(-0.004))
        assertEquals(0, Market.direction(null))
    }

    @Test
    fun `the corners are NIFTY, BANK, SENSEX and GIFT Nifty only when the feed has it`() {
        val corners = Market.corners(Market.parse(weekend)!!)
        assertEquals(Market.Corner("NIFTY", "25,607", "▼1.07%", -1, false), corners[0])
        assertEquals(Market.Corner("BANK", "63,041", "▼0.78%", -1, false), corners[1])
        assertEquals(Market.Corner("SENSEX", "83,339", "—", 0, false), corners[2])
        // No Day P&L source: the fourth corner stays empty without GIFT Nifty.
        assertNull(corners[3])
        val withGift = Market.corners(Market.parse("""{"state":"preopen","indices":[],"gift":{"price":25790.5,"changePercent":0.3,"live":true}}""")!!)
        assertNull(withGift[0])
        assertEquals(Market.Corner("GIFT NIFTY", "25,791", "▲0.30%", 1, true), withGift[3])
    }

    @Test
    fun `the chip never says closed`() {
        assertEquals("Fri close", Market.chip(Market.parse(weekend)!!))
        assertEquals("Live", Market.chip(Market.parse("""{"state":"open","indices":[{"key":"NIFTY","live":true}]}""")!!))
        assertEquals("Pre-open", Market.chip(Market.parse("""{"state":"preopen","indices":[]}""")!!))
        assertEquals("Holiday", Market.chip(Market.parse("""{"state":"holiday","indices":[]}""")!!))
        assertNull(Market.chip(Market.parse("""{"state":"weekend","chip":"Market closed","indices":[]}""")!!))
        assertNull(Market.chip(Market.parse("""{"indices":[]}""")!!))
    }

    @Test
    fun `signed money and percentages are found, other dashes and pluses are not`() {
        val text = "Market gira. NIFTY 25,607, −1.07%. Stop lag gaya. -₹4,000. Run +₹3,200, BANK +0.42%."
        val found = Figures.signed(text).map { text.substring(it.start, it.end) to it.up }
        assertEquals(listOf("−1.07%" to false, "-₹4,000" to false, "+₹3,200" to true, "+0.42%" to true), found)
        for (plain in listOf("Call +91 98765 43210", "pages 5-10", "- 25 items", "2026-11-29", "AWS-OK", "x-1%")) {
            assertEquals(plain, emptyList<Figures.Span>(), Figures.signed(plain))
        }
    }
}
