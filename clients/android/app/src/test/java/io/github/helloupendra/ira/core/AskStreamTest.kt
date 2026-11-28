package io.github.helloupendra.ira.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AskStreamTest {
    @Test
    fun `the request continues the conversation`() {
        assertEquals("""{"text":"mere phone par kaunse tools hain?","conversation_id":"c1"}""", AskStream.body("mere phone par kaunse tools hain?", "c1"))
        assertEquals("""{"text":"hi"}""", AskStream.body("hi", null))
    }

    @Test
    fun `server-sent events become events, other lines are skipped`() {
        assertEquals(AskStream.Event.Start("c1"), AskStream.parseLine("""data: {"type": "start", "conversation_id": "c1"}"""))
        assertEquals(AskStream.Event.Tool("calls_recent"), AskStream.parseLine("""data: {"type": "tool", "id": "t1", "name": "calls_recent", "arguments": {}}"""))
        assertEquals(AskStream.Event.Delta("Avery"), AskStream.parseLine("""data:{"type": "delta", "text": "Avery"}"""))
        assertEquals(AskStream.Event.Error("no model could answer"), AskStream.parseLine("""data: {"type": "error"}"""))
        assertEquals(
            AskStream.Event.Done("Avery Stone ka call tha.", "c1", 812),
            AskStream.parseLine("""data: {"type": "done", "text": "Avery Stone ka call tha.", "model": "demo:router", "conversation_id": "c1", "message_id": 812}"""),
        )
        // A reply that switched the mode says so: the phone that asked switches at once.
        assertEquals(
            AskStream.Event.Done("Kaam mode on.", "c1", null, IraMode.KAAM),
            AskStream.parseLine("""data: {"type": "done", "text": "Kaam mode on.", "model": null, "mode": "kaam", "conversation_id": "c1"}"""),
        )
        assertNull((AskStream.parseLine("""data: {"type": "done", "text": "x", "mode": "halo"}""") as AskStream.Event.Done).mode)
        val action = AskStream.parseLine("""data: {"type": "action", "action": {"id": "a1", "tool": "call_place", "summary": "call Avery", "tier": 2, "can_approve": true}}""")
        assertTrue(action is AskStream.Event.Action && action.card.tier == 2)
        // A tool's end: its receipt shows before the answer comes.
        assertEquals(AskStream.Event.ToolResult("calls_recent", false), AskStream.parseLine("""data: {"type": "tool_result", "name": "calls_recent", "ok": false}"""))
        for (line in listOf("", ": keepalive", "event: message", "data: not json", """data: {"type": "something_new"}""")) {
            assertNull(line, AskStream.parseLine(line))
        }
    }

    @Test
    fun `failures say what to do`() {
        assertTrue(AskStream.failure(401).contains("Pair it again"))
        assertTrue(AskStream.failure(429).contains("busy"))
        assertTrue(AskStream.failure(502).contains("Send it again"))
    }

    @Test
    fun `info says whether live calls work and who speaks`() {
        val info = ServerInfo.parse("""{"name": "Ira", "version": "0.3", "stt": null, "tts": null, "browser_stt": "fallback", "live": false, "mic_language": "hi-IN", "tools": [], "user": {}, "permissions": []}""")!!
        assertEquals(false, info.live)
        assertNull(info.tts)
        assertEquals("hi-IN", info.micLanguage)
        val live = ServerInfo.parse("""{"name": "Ira", "live": true, "tts": "polly", "mic_language": "xx"}""")!!
        assertTrue(live.live)
        assertEquals("polly", live.tts)
        assertEquals("en-IN", live.micLanguage)
        assertNull(ServerInfo.parse("<html>"))
    }
}
