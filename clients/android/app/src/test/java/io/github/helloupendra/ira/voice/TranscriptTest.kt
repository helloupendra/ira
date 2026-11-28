package io.github.helloupendra.ira.voice

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

class TranscriptTest {
    @Test
    fun `a second call's first answer is a new line, not the first call's`() {
        val transcript = Transcript()
        val first = LiveSession.lineKey(call = 1, generation = 1, turn = 1)
        transcript.add(Transcript.Line("$first:you", false, "Mac par kaun sa session chal raha hai?"))
        transcript.ira(first) { it.copy(text = "Two sessions are running.") }

        // The next call connects for the first time too, and its turns start at 1 again.
        val second = LiveSession.lineKey(call = 2, generation = 1, turn = 1)
        assertNotEquals(first, second)
        transcript.add(Transcript.Line("$second:you", false, "Kal ki appointment kab hai?"))
        transcript.ira(second) { it.copy(text = it.text + "Your appointment is at") }
        transcript.ira(second) { it.copy(text = it.text + " 10:30 tomorrow.") }

        val lines = transcript.lines.value
        assertEquals(4, lines.size)
        assertEquals("Two sessions are running.", lines[1].text)
        assertEquals("Your appointment is at 10:30 tomorrow.", lines.last { it.fromIra }.text)
    }

    @Test
    fun `a reconnect within a call keeps its lines apart too`() {
        assertNotEquals(LiveSession.lineKey(1, 1, 1), LiveSession.lineKey(1, 2, 1))
    }
}

class TurnTest {
    private fun you(key: String, text: String) = Transcript.Line(key, false, text)

    private fun ira(key: String, text: String, id: Long? = null, stopped: Boolean = false) = Transcript.Line(key, true, text, stopped = stopped, messageId = id)

    @Test
    fun `the conversation becomes exchanges, the newest last`() {
        val turns =
            Turn.of(
                listOf(
                    you("a:you", "Aaj kaunsa din hai?"),
                    ira("a", "Sunday.", 1),
                    you("b:you", "Market kaisa raha?"),
                    ira("b", "Market gira.", 2),
                    // Ira carries on after an approved action: the same exchange.
                    ira("reply:x", "Push ho gaya.", 3),
                ),
            )
        assertEquals(2, turns.size)
        assertEquals("Aaj kaunsa din hai?", turns[0].question?.text)
        assertEquals("Sunday.", turns[0].answer)
        assertEquals("b:you", turns[1].key)
        assertEquals("Market gira.\n\nPush ho gaya.", turns[1].answer)
        assertEquals(3L, turns[1].reportable?.messageId)
    }

    @Test
    fun `a question without its answer yet, and an answer without a question`() {
        val waiting = Turn.of(listOf(you("a:you", "Hi"), ira("a", "Hello", 1), you("b:you", "Kya haal?")))
        assertEquals(2, waiting.size)
        assertEquals("", waiting[1].answer)
        assertEquals(null, waiting[1].reportable)
        val note = Turn.of(listOf(ira("n", "Done: the push went through.")))
        assertEquals(1, note.size)
        assertEquals(null, note[0].question)
        assertEquals("n", note[0].key)
        assertEquals(emptyList<Turn>(), Turn.of(emptyList()))
    }

    @Test
    fun `an answer cut short says so`() {
        val turns = Turn.of(listOf(you("a:you", "Story sunao"), ira("a", "Ek baar ek raja tha ", stopped = true)))
        assertEquals("Ek baar ek raja tha (stopped)", turns[0].answer)
    }
}
