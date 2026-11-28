package io.github.helloupendra.ira.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ModesTest {
    @Test
    fun `the three modes by their wire names, in the switcher's order`() {
        assertEquals(listOf("sukoon", "kaam", "market"), IraMode.entries.map { it.wire })
        assertEquals(listOf("Sukoon", "Kaam", "Market"), IraMode.entries.map { it.label })
        assertEquals(IraMode.KAAM, IraMode.from("kaam"))
        assertNull(IraMode.from("Kaam"))
        assertNull(IraMode.from("halo"))
        assertNull(IraMode.from(null))
    }

    @Test
    fun `the requests the server expects`() {
        assertEquals("""{"mode":"sukoon"}""", Modes.body(IraMode.SUKOON))
        assertEquals("""{"market":true}""", Modes.dailyBody(true))
        assertEquals("""{"market":false}""", Modes.dailyBody(false))
    }

    @Test
    fun `a ModeView is read, and anything without a known mode is not`() {
        assertEquals(
            Modes.View(IraMode.KAAM, "voice", 1764380000.0, null, marketDaily = true),
            Modes.parse("""{"mode":"kaam","source":"voice","since":1764380000.0,"until":null,"market_daily":true}"""),
        )
        // An older server says nothing of Roz khud karo, or of who set it.
        assertEquals(Modes.View(IraMode.SUKOON, "default", null, null, false), Modes.parse("""{"mode":"sukoon"}"""))
        assertNull(Modes.parse("""{"detail":"Not Found"}"""))
        assertNull(Modes.parse("""{"mode":"whisper"}"""))
        assertNull(Modes.parse("<html>"))
    }

    @Test
    fun `a choice shows at once, and what the server says meanwhile waits until it has landed`() {
        val sync = ModeSync()
        assertEquals(IraMode.SUKOON, sync.shown)
        assertTrue(sync.choose(IraMode.KAAM))
        sync.sending()
        // A push of an older switch arrives while the choice is on its way: held back.
        assertNull(sync.told(IraMode.MARKET))
        assertEquals(IraMode.KAAM, sync.shown)
        // The choice landed: read the server again, since something was held back.
        assertTrue(sync.sent())
        assertEquals(IraMode.KAAM, sync.shown)
    }

    @Test
    fun `nothing held back, nothing to read again`() {
        val sync = ModeSync()
        sync.choose(IraMode.MARKET)
        sync.sending()
        assertFalse(sync.sent())
        // Choosing the mode already shown changes nothing on screen.
        assertFalse(sync.choose(IraMode.MARKET))
    }

    @Test
    fun `a push or a reply's switch changes the screen once`() {
        val sync = ModeSync()
        assertEquals(IraMode.MARKET, sync.told(IraMode.MARKET))
        assertNull(sync.told(IraMode.MARKET))
        assertEquals(IraMode.MARKET, sync.shown)
    }

    @Test
    fun `a read that set off before a newer change is ignored`() {
        val sync = ModeSync()
        val ticket = sync.ticket()
        sync.choose(IraMode.KAAM)
        assertNull(sync.read(IraMode.SUKOON, ticket))
        assertEquals(IraMode.KAAM, sync.shown)
        val fresh = sync.ticket()
        assertEquals(IraMode.MARKET, sync.read(IraMode.MARKET, fresh))
        assertEquals(IraMode.MARKET, sync.shown)
        // The same answer again changes nothing.
        assertNull(sync.read(IraMode.MARKET, sync.ticket()))
    }

    @Test
    fun `a read while a choice is on its way is ignored`() {
        val sync = ModeSync()
        sync.choose(IraMode.KAAM)
        sync.sending()
        val ticket = sync.ticket()
        assertNull(sync.read(IraMode.SUKOON, ticket))
        assertFalse(sync.sent())
        assertEquals(IraMode.KAAM, sync.shown)
    }
}
