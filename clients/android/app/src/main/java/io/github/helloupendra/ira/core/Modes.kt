package io.github.helloupendra.ira.core

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * Ira's three moods (`docs/design/modes.md`): one Ira, and a mode changes only how it looks,
 * how it talks and how alerts reach the person. Sukoon is the default and where Ira opens.
 */
enum class IraMode(val wire: String, val label: String, val note: String) {
    SUKOON("sukoon", "Sukoon", "normal"),
    KAAM("kaam", "Kaam", "work"),
    MARKET("market", "Market", "trading"),
    ;

    companion object {
        fun from(wire: String?): IraMode? = entries.firstOrNull { it.wire == wire }
    }
}

/** The server's side of modes: `GET`/`PUT /v1/me/mode`, Roz khud karo, and the suggestion card. */
object Modes {
    const val PATH = "/v1/me/mode"
    const val DAILY_PATH = "/v1/me/mode/daily"

    fun body(mode: IraMode): String = jsonText { put("mode", JsonPrimitive(mode.wire)) }

    /** Roz khud karo: Market mode by itself at each open, until the close. */
    fun dailyBody(market: Boolean): String = jsonText { put("market", JsonPrimitive(market)) }

    /** `ModeView`: the mode now, who set it (`voice`, `hand`, `context`, `default`) and when. */
    data class View(val mode: IraMode, val source: String, val since: Double?, val until: Double?, val marketDaily: Boolean = false)

    fun parse(body: String): View? = parseObject(body)?.let(::view)

    /** A `ModeView`, or the same fields in a device frame; null without a mode this app knows. */
    fun view(m: JsonObject): View? {
        val mode = IraMode.from(m.string("mode")) ?: return null
        return View(mode, m.string("source") ?: "default", m.double("since"), m.double("until"), m.bool("market_daily") == true)
    }

    /**
     * A context suggestion ("Market khulne wala hai. Market mode on karun?"), or after the
     * close the offer to step back. [daily]: it may offer Roz khud karo.
     */
    data class Suggestion(val mode: IraMode, val text: String, val daily: Boolean)
}

/**
 * Which mode is on screen, kept in step with the server without flicker. The person's own
 * choice shows at once and is sent; while a choice is on its way, what the server says is
 * held back (it may be older than the choice), and read again once the choice has landed.
 * A read that set off before a newer change is ignored. Not thread-safe: the main thread.
 */
class ModeSync(initial: IraMode = IraMode.SUKOON) {
    var shown: IraMode = initial
        private set

    private var sending = 0
    private var missed = false
    private var generation = 0

    /** The person chose [mode] here: true when the screen changes. Send it after this. */
    fun choose(mode: IraMode): Boolean {
        generation++
        if (mode == shown) return false
        shown = mode
        return true
    }

    /** A choice is on its way to the server. */
    fun sending() {
        sending++
    }

    /** A choice reached the server, or failed: true when the server must be read again now. */
    fun sent(): Boolean {
        sending = maxOf(0, sending - 1)
        if (sending == 0 && missed) {
            missed = false
            return true
        }
        return false
    }

    /** The server told of a switch (a push, or the answer to an ask): the mode to show now, or null. */
    fun told(mode: IraMode): IraMode? {
        if (sending > 0) {
            missed = true
            return null
        }
        generation++
        if (mode == shown) return null
        shown = mode
        return mode
    }

    /** Taken before a read of the server's mode, and handed back with its answer to [read]. */
    fun ticket(): Int = generation

    /** The server's mode, read with [ticket]: the mode to show now, or null. */
    fun read(mode: IraMode, ticket: Int): IraMode? {
        if (ticket != generation || sending > 0) return null
        if (mode == shown) return null
        generation++
        shown = mode
        return mode
    }
}
