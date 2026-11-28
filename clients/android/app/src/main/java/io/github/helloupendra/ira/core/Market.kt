package io.github.helloupendra.ira.core

import java.math.BigDecimal
import java.math.RoundingMode
import kotlinx.serialization.json.JsonObject

/**
 * Market mode's prices: `GET /v1/me/market`, the OpenFNO price feed passed through as it is.
 * Only what the feed says is shown; a price it leaves out is a dash, never a guess. The word
 * "closed" is never shown: out of hours the feed's own chip ("Fri close") says when it is from.
 */
object Market {
    const val PATH = "/v1/me/market"

    /** How often to ask while Market mode is on screen: every 3 s while the market is open. */
    const val OPEN_MS = 3_000L
    const val QUIET_MS = 60_000L

    data class Index(
        val key: String,
        val name: String,
        val price: Double?,
        val change: Double?,
        val changePercent: Double?,
        val live: Boolean,
    )

    data class Gift(val name: String, val price: Double?, val changePercent: Double?, val live: Boolean)

    data class Feed(val state: String, val chip: String?, val sessionDate: String?, val indices: List<Index>, val gift: Gift?) {
        val open: Boolean
            get() = state == "open"

        fun index(key: String): Index? = indices.firstOrNull { it.key.equals(key, ignoreCase = true) }
    }

    /** The feed, or null when the body is not one (no `indices` list). */
    fun parse(body: String): Feed? {
        val m = parseObject(body) ?: return null
        val list = m.array("indices") ?: return null
        val indices =
            list.mapNotNull { item ->
                val o = item as? JsonObject ?: return@mapNotNull null
                val key = o.string("key")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                Index(key, o.string("name") ?: key, o.double("price"), o.double("change"), o.double("changePercent"), o.bool("live") == true)
            }
        val gift =
            m.obj("gift")?.let {
                Gift(it.string("name") ?: "GIFT Nifty", it.double("price"), it.double("changePercent"), it.bool("live") == true)
            }
        return Feed(m.string("state").orEmpty(), m.string("chip")?.takeIf { it.isNotBlank() }, m.string("sessionDate"), indices, gift)
    }

    fun pollMillis(feed: Feed?): Long = if (feed?.open == true) OPEN_MS else QUIET_MS

    /** 25607.2 → "25,607.20"; 125607 → "1,25,607": Indian grouping, the last three then pairs. */
    fun grouped(value: Double, decimals: Int = 2): String {
        val rounded = BigDecimal.valueOf(value).setScale(decimals, RoundingMode.HALF_UP)
        val negative = rounded.signum() < 0
        val plain = rounded.abs().toPlainString()
        val whole = plain.substringBefore('.')
        val fraction = if (decimals > 0) "." + plain.substringAfter('.') else ""
        val out = StringBuilder()
        if (whole.length <= 3) {
            out.append(whole)
        } else {
            val head = whole.substring(0, whole.length - 3)
            val start = head.length % 2
            if (start == 1) out.append(head[0])
            var i = start
            while (i < head.length) {
                if (out.isNotEmpty()) out.append(',')
                out.append(head, i, i + 2)
                i += 2
            }
            out.append(',').append(whole.takeLast(3))
        }
        return (if (negative) MINUS else "") + out + fraction
    }

    /** A price, or a dash when the feed has none. */
    fun price(value: Double?, decimals: Int = 2): String = value?.let { grouped(it, decimals) } ?: DASH

    /** "▼1.07%" or "▲0.42%", as in the corners; a dash when unknown. */
    fun arrowPercent(percent: Double?): String {
        percent ?: return DASH
        val arrow = when (direction(percent)) {
            -1 -> "▼"
            1 -> "▲"
            else -> ""
        }
        return arrow + grouped(kotlin.math.abs(percent), 2) + "%"
    }

    /** "−1.07%" or "+0.42%"; a dash when unknown. */
    fun signedPercent(percent: Double?): String {
        percent ?: return DASH
        val sign = when (direction(percent)) {
            -1 -> MINUS
            1 -> "+"
            else -> ""
        }
        return sign + grouped(kotlin.math.abs(percent), 2) + "%"
    }

    /** -1 down, 1 up, 0 flat or unknown (at two decimals, as shown). */
    fun direction(value: Double?): Int {
        value ?: return 0
        return BigDecimal.valueOf(value).setScale(2, RoundingMode.HALF_UP).signum()
    }

    /** One corner round the ring: "NIFTY", "25,607", "▼1.07%". */
    data class Corner(val label: String, val price: String, val change: String, val direction: Int, val live: Boolean)

    /**
     * The four corners: NIFTY, BANK, SENSEX, and GIFT Nifty when the feed has it (the design's
     * Day P&L corner has no source yet). A corner the feed says nothing about is null.
     */
    fun corners(feed: Feed): List<Corner?> {
        fun corner(label: String, index: Index?) =
            index?.let { Corner(label, price(it.price, 0), arrowPercent(it.changePercent), direction(it.changePercent), it.live) }
        val gift = feed.gift?.let { Corner("GIFT NIFTY", price(it.price, 0), arrowPercent(it.changePercent), direction(it.changePercent), it.live) }
        return listOf(corner("NIFTY", feed.index("NIFTY")), corner("BANK", feed.index("BANKNIFTY")), corner("SENSEX", feed.index("SENSEX")), gift)
    }

    /**
     * The words above the ring: "LIVE" while the open market's prices are live, else the feed's
     * chip ("Fri close"), else its state in words. Never "closed".
     */
    fun chip(feed: Feed): String? {
        val words =
            when {
                feed.open && feed.indices.any { it.live } -> "Live"
                feed.chip != null -> feed.chip
                else ->
                    when (feed.state) {
                        "open" -> "Open"
                        "preopen" -> "Pre-open"
                        "evening" -> "Evening"
                        "weekend" -> "Weekend"
                        "holiday" -> "Holiday"
                        else -> null
                    }
            }
        return words?.takeUnless { it.contains("closed", ignoreCase = true) }
    }

    const val MINUS = "−"
    const val DASH = "—"
}

/** The signed money and percentages in Ira's words ("−1.07%", "+₹3,200"), to colour them. */
object Figures {
    data class Span(val start: Int, val end: Int, val up: Boolean)

    // A sign at the start of a word, then a rupee amount or a percentage: "−₹4,000", "+0.42%".
    // Phone numbers (+91 ...), ranges (5-10) and list dashes ("- 25 items") are left alone.
    private val SIGNED = Regex("""(?<![\w.,₹%])([−+-])(?:₹\s?\d(?:[\d,]*\d)?(?:\.\d+)?|\d(?:[\d,]*\d)?(?:\.\d+)?%)""")

    fun signed(text: String): List<Span> =
        SIGNED.findAll(text).map { Span(it.range.first, it.range.last + 1, it.groupValues[1] == "+") }.toList()
}
