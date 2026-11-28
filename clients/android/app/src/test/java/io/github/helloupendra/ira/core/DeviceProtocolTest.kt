package io.github.helloupendra.ira.core

import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceProtocolTest {
    @Test
    fun `the hello says kind android and lists the tools with skill and tier`() {
        val tools = ToolCatalog.forFlavor(Flavor.PLAY)
        val hello = parseObject(DeviceProtocol.hello("Pixel 7", "0.1.0", tools))!!
        assertEquals("hello", hello.string("type"))
        assertEquals("android", hello.string("kind"))
        assertEquals("Pixel 7", hello.string("label"))
        assertEquals("0.1.0", hello.string("version"))
        val listed = hello["tools"]!!.jsonArray.map { it.jsonObject }
        assertEquals(tools.size, listed.size)
        val call = listed.first { it.string("name") == "call_place" }
        assertEquals("calls", call.string("skill"))
        assertEquals(2, call.int("tier"))
        assertEquals("object", call.obj("parameters")!!.string("type"))
    }

    @Test
    fun `both builds pass the server's hello rules`() {
        for (flavor in Flavor.entries) {
            assertEquals(emptyList<String>(), DeviceProtocol.problems(ToolCatalog.forFlavor(flavor)))
        }
    }

    @Test
    fun `the server's frames are understood`() {
        assertEquals(
            DeviceFrame.Welcome(3, "Pixel 7", listOf("calls"), "Ira", "Hey Ira"),
            DeviceProtocol.parse("""{"type": "welcome", "deviceId": 3, "label": "Pixel 7", "skills": ["calls"], "assistant": "Ira", "wakePhrase": "Hey Ira"}"""),
        )
        val call = DeviceProtocol.parse("""{"type": "call", "id": "9b0c", "tool": "calls_recent", "args": {"limit": 3}}""") as DeviceFrame.Call
        assertEquals("9b0c", call.id)
        assertEquals("calls_recent", call.tool)
        assertEquals(3, call.args.int("limit"))
        // Not said: not asked on this phone (an older server says nothing).
        assertEquals(false, call.here)
        val here = DeviceProtocol.parse("""{"type": "call", "id": "9b0d", "tool": "sms_read", "args": {}, "here": true}""") as DeviceFrame.Call
        assertEquals(true, here.here)
        assertEquals(DeviceFrame.Skills(listOf("calls", "contacts")), DeviceProtocol.parse("""{"type": "skills", "skills": ["calls", "contacts"]}"""))
        assertEquals(DeviceFrame.Event("task_done", "Done", "The task finished.", at = 1.0), DeviceProtocol.parse("""{"type": "event", "event": "task_done", "title": "Done", "text": "The task finished.", "at": 1.0}"""))
        assertEquals(DeviceFrame.Ping, DeviceProtocol.parse("""{"type": "ping"}"""))
        assertTrue(DeviceProtocol.parse("""{"type": "call", "tool": "x"}""") is DeviceFrame.Unknown)
        assertTrue(DeviceProtocol.parse("nope") is DeviceFrame.Unknown)
    }

    @Test
    fun `an urgent event says so, any other is normal`() {
        val urgent = DeviceProtocol.parse("""{"type": "event", "event": "stop_hit", "title": "Stop hit", "text": "Position closed", "at": 1764396720.0, "urgency": "urgent"}""") as DeviceFrame.Event
        assertTrue(urgent.urgent)
        assertEquals(1764396720.0, urgent.at!!, 0.0)
        for (urgency in listOf("normal", "info", "URGENT")) {
            val event = DeviceProtocol.parse("""{"type": "event", "event": "x", "title": "t", "text": "x", "urgency": "$urgency"}""") as DeviceFrame.Event
            assertFalse(urgency, event.urgent)
        }
    }

    @Test
    fun `a mode switch made elsewhere`() {
        assertEquals(
            DeviceFrame.Mode(Modes.View(IraMode.KAAM, "voice", 1764380000.0, null)),
            DeviceProtocol.parse("""{"type":"mode","mode":"kaam","source":"voice","since":1764380000.0,"until":null}"""),
        )
        assertTrue(DeviceProtocol.parse("""{"type":"mode","mode":"halo"}""") is DeviceFrame.Unknown)
        assertTrue(DeviceProtocol.parse("""{"type":"mode"}""") is DeviceFrame.Unknown)
    }

    @Test
    fun `a mode suggestion, with Roz khud karo only when daily`() {
        assertEquals(
            DeviceFrame.ModeSuggestion(Modes.Suggestion(IraMode.MARKET, "Market khulne wala hai. Market mode on karun?", daily = true)),
            DeviceProtocol.parse("""{"type":"mode_suggestion","mode":"market","text":"Market khulne wala hai. Market mode on karun?","daily":true}"""),
        )
        val back = DeviceProtocol.parse("""{"type":"mode_suggestion","mode":"kaam","text":"Aaj ki trading poori. Wapas Kaam mode mein chalein?","daily":false}""") as DeviceFrame.ModeSuggestion
        assertEquals(IraMode.KAAM, back.suggestion.mode)
        assertFalse(back.suggestion.daily)
        // An older server leaves daily out: no Roz khud karo.
        assertFalse((DeviceProtocol.parse("""{"type":"mode_suggestion","mode":"market","text":"Market mode?"}""") as DeviceFrame.ModeSuggestion).suggestion.daily)
        assertTrue(DeviceProtocol.parse("""{"type":"mode_suggestion","mode":"market","text":""}""") is DeviceFrame.Unknown)
        assertTrue(DeviceProtocol.parse("""{"type":"mode_suggestion","mode":"x","text":"Hi"}""") is DeviceFrame.Unknown)
    }

    @Test
    fun `results carry the call's id`() {
        val ok = parseObject(DeviceProtocol.result("9b0c", buildJsonObject { put("summary", JsonPrimitive("2 calls")) }))!!
        assertEquals("9b0c", ok.string("id"))
        assertEquals(true, ok.bool("ok"))
        assertEquals("2 calls", ok.obj("content")!!.string("summary"))
        val bad = parseObject(DeviceProtocol.failure("9b0c", "x".repeat(900)))!!
        assertEquals(false, bad.bool("ok"))
        assertEquals(500, bad.string("error")!!.length)
    }
}

class ToolCatalogTest {
    private val play = ToolCatalog.forFlavor(Flavor.PLAY).associateBy { it.name }
    private val personal = ToolCatalog.forFlavor(Flavor.PERSONAL).associateBy { it.name }

    @Test
    fun `the owner's example has its three tools`() {
        for (name in listOf("calls_recent", "contacts_lookup", "call_place")) {
            assertTrue(name in play)
            assertTrue(name in personal)
        }
    }

    @Test
    fun `Play Lite offers no SMS or call-log tool, and keeps the rest`() {
        val lite = ToolCatalog.forFlavor(Flavor.PLAY_LITE).associateBy { it.name }
        for (hidden in listOf("calls_recent", "sms_read", "sms_send")) assertFalse(hidden, hidden in lite)
        for (kept in listOf("call_place", "contacts_lookup", "notifications_read", "notification_reply", "app_open", "url_open", "media_play", "calendar_read")) {
            assertTrue(kept, kept in lite)
        }
        assertFalse(lite.values.any { it.restricted })
        assertFalse(lite.values.any { SpecialAccess.ACCESSIBILITY in it.special })
        assertFalse(lite.values.any { tool -> tool.permissions.any { it in setOf(Permissions.READ_CALL_LOG, Permissions.READ_SMS, Permissions.SEND_SMS) } })
        assertEquals(play.size - 3, lite.size)
    }

    @Test
    fun `the build is told by its flavour name`() {
        assertEquals(Flavor.PLAY, Flavor.of("play"))
        assertEquals(Flavor.PLAY_LITE, Flavor.of("playLite"))
        assertEquals(Flavor.PERSONAL, Flavor.of("personal"))
        assertTrue(Flavor.PLAY_LITE.play)
        assertFalse(Flavor.PERSONAL.play)
    }

    @Test
    fun `the Play build has no Accessibility tool`() {
        assertFalse(play.values.any { SpecialAccess.ACCESSIBILITY in it.special })
        assertFalse("screen_read" in play)
        assertFalse("screen_act" in play)
        assertTrue("screen_read" in personal)
        assertTrue("screen_act" in personal)
    }

    @Test
    fun `SMS and call-log tools are marked restricted, and only they`() {
        val restricted = play.values.filter { it.restricted }.map { it.name }.toSet()
        assertEquals(setOf("calls_recent", "sms_read", "sms_send"), restricted)
        val needing = play.values.filter { tool -> tool.permissions.any { it in setOf(Permissions.READ_CALL_LOG, Permissions.READ_SMS, Permissions.SEND_SMS) } }
        assertEquals(restricted, needing.map { it.name }.toSet())
    }

    @Test
    fun `tiers are 0 to read, 1 to open or play, 2 to call, send, reply or change the calendar, 3 for the screen`() {
        val tiers = personal.mapValues { it.value.tier }
        for (read in listOf("calls_recent", "contacts_lookup", "sms_read", "notifications_read", "calendar_read", "location_now")) assertEquals(read, 0, tiers[read])
        for (small in listOf("app_open", "url_open", "media_play", "maps_navigate", "media_control", "alarm_set", "timer_set", "reminder_set", "settings_toggle")) {
            assertEquals(small, 1, tiers[small])
        }
        for (outward in listOf("call_place", "sms_send", "notification_reply", "calendar_add")) assertEquals(outward, 2, tiers[outward])
        for (screen in listOf("screen_read", "screen_act")) assertEquals(screen, 3, tiers[screen])
    }

    @Test
    fun `the screen is the last resort, and direct tools say to use them instead`() {
        for (screen in listOf("screen_read", "screen_act")) {
            val description = personal.getValue(screen).description
            assertTrue(description.startsWith("Last resort: each use needs the person's PIN. Prefer a specific tool"))
        }
        for (direct in listOf("app_open", "url_open", "media_play")) {
            assertTrue(direct, personal.getValue(direct).description.contains("never screen_act"))
            assertTrue(direct in play)
        }
        assertTrue(personal.getValue("url_open").description.contains("https://www.youtube.com/results?search_query="))
    }

    @Test
    fun `skills are the server's names`() {
        val allowed = setOf("calls", "contacts", "messages", "notifications", "calendar", "reminders", "apps", "location", "media", "settings", "screen")
        assertTrue(personal.values.all { it.skill in allowed })
    }

    @Test
    fun `calls and sends name their exact target`() {
        for (name in listOf("call_place", "sms_send")) {
            val properties = personal.getValue(name).parameters["properties"]!!.jsonObject
            assertTrue("number" in properties && "name" in properties)
        }
        val required = personal.getValue("sms_send").parameters["required"]!!.jsonArray.map { it.jsonPrimitive.content }
        assertEquals(listOf("number", "text"), required)
    }

    @Test
    fun `location is coarse on Play and fine in the personal build`() {
        assertEquals(listOf(Permissions.COARSE_LOCATION), play.getValue("location_now").permissions)
        assertEquals(listOf(Permissions.FINE_LOCATION), personal.getValue("location_now").permissions)
    }
}
