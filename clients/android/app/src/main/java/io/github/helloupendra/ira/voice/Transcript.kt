package io.github.helloupendra.ira.voice

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update

/**
 * The conversation on screen, shared by a live call and the phone's own speech mode, so
 * switching between them keeps what was said. In memory only; never written anywhere.
 */
class Transcript {
    /**
     * One line. [key] tells lines apart across modes and reconnects; [messageId] is the
     * server's id of one of Ira's answers once it is complete (for Report).
     */
    data class Line(
        val key: String,
        val fromIra: Boolean,
        val text: String,
        val stopped: Boolean = false,
        val messageId: Long? = null,
    )

    private val state = MutableStateFlow<List<Line>>(emptyList())
    val lines: StateFlow<List<Line>> = state

    fun add(line: Line) {
        state.update { (it + line).takeLast(MAX_LINES) }
    }

    /** Change Ira's line [key], or start it. */
    fun ira(key: String, change: (Line) -> Line) {
        state.update { lines ->
            val index = lines.indexOfLast { it.key == key }
            val out = lines.toMutableList()
            if (index >= 0) out[index] = change(out[index]) else out += change(Line(key, true, ""))
            out.takeLast(MAX_LINES)
        }
    }

    /** Another Ira: the old conversation belongs to the old server. */
    fun clear() {
        state.value = emptyList()
    }

    /** Forget Ira's line [key] so far: it was a lead-in before a tool, not the answer. */
    fun drop(key: String) {
        state.update { lines -> lines.filterNot { it.key == key && it.fromIra } }
    }

    /** The person's own line [key]: its words are in a newer line now. */
    fun dropYours(key: String) {
        state.update { lines -> lines.filterNot { it.key == key && !it.fromIra } }
    }

    fun stopped(key: String) {
        state.update { lines -> lines.map { if (it.key == key) it.copy(stopped = true) else it } }
    }

    private companion object {
        const val MAX_LINES = 60
    }
}

/**
 * One exchange: what the person asked, and Ira's answer to it (none yet while it comes). A
 * mode's screen shows the newest exchange large and the earlier ones above it.
 */
data class Turn(val question: Transcript.Line?, val answers: List<Transcript.Line>) {
    val key: String
        get() = question?.key ?: answers.firstOrNull()?.key.orEmpty()

    /** Ira's words, paragraph by paragraph; "(stopped)" after an answer cut short. */
    val answer: String
        get() = answers.filter { it.text.isNotBlank() }.joinToString("\n\n") { if (it.stopped) it.text.trimEnd() + " (stopped)" else it.text.trim() }

    /** The answer a person can report: the last one the server gave an id. */
    val reportable: Transcript.Line?
        get() = answers.lastOrNull { it.messageId != null }

    companion object {
        /** The conversation's lines as exchanges, in order. */
        fun of(lines: List<Transcript.Line>): List<Turn> {
            val out = ArrayList<Turn>()
            var question: Transcript.Line? = null
            var answers = ArrayList<Transcript.Line>()
            var open = false
            for (line in lines) {
                if (!line.fromIra) {
                    if (open) out += Turn(question, answers)
                    question = line
                    answers = ArrayList()
                    open = true
                } else {
                    if (!open) {
                        question = null
                        answers = ArrayList()
                        open = true
                    }
                    answers += line
                }
            }
            if (open) out += Turn(question, answers)
            return out
        }
    }
}

enum class TalkMode {
    /** `/v1/voice/live`: the server hears and speaks; barge-in. */
    LIVE,

    /** The phone recognises speech and speaks; the text goes through `/v1/ask/stream`. */
    PHONE,

    /** Typing only. */
    TEXT,
}

/** A conversation the talk screen drives: a live call, or the phone's own speech and typing. */
interface Conversation {
    val ui: StateFlow<CallUi>
    val mode: TalkMode

    /** Send a typed turn. [done] gets null once Ira has it, or what went wrong (keep the text). */
    fun send(text: String, done: (String?) -> Unit)

    /** The microphone on (the talk button). */
    fun startListening()

    fun stopIra()

    fun dismissAction()

    fun note(text: String)

    fun end(reason: String? = null)
}
