package io.github.helloupendra.ira.core

/**
 * A feed item's text, as its sender wrote it: Telegram-style HTML (`<b>`, `<i>`, `<u>`, `<s>`,
 * `<code>`, `<pre>`, `<a>`, `<blockquote>`). It is never parsed as HTML. Only the tags on the
 * allow-list become styles; any other tag is dropped and its words kept as text; a link keeps
 * an address only when it is `http`, `https` or `mailto`; entities become characters. The web
 * app's `IraMarkup.telegram` draws the same list the same way.
 */
object FeedText {
    /** A stretch of text and the styles of the tags around it. [link]: a safe address, or null. */
    data class Run(
        val text: String,
        val bold: Boolean = false,
        val italic: Boolean = false,
        val underline: Boolean = false,
        val strike: Boolean = false,
        val code: Boolean = false,
        val quote: Boolean = false,
        val link: String? = null,
    )

    private enum class Style { BOLD, ITALIC, UNDERLINE, STRIKE, CODE, QUOTE, LINK, NONE }

    /** Telegram's tags, and the style each becomes. */
    private val TAGS =
        mapOf(
            "b" to Style.BOLD, "strong" to Style.BOLD,
            "i" to Style.ITALIC, "em" to Style.ITALIC,
            "u" to Style.UNDERLINE, "ins" to Style.UNDERLINE,
            "s" to Style.STRIKE, "strike" to Style.STRIKE, "del" to Style.STRIKE,
            "code" to Style.CODE, "pre" to Style.CODE,
            "blockquote" to Style.QUOTE,
            "a" to Style.LINK,
            "tg-spoiler" to Style.NONE, "span" to Style.NONE,
        )
    private val TAG = Regex("""<(/?)([a-zA-Z][\w-]*)((?:\s[^<>]*)?)/?>""")
    private val HREF = Regex("""\shref\s*=\s*("([^"]*)"|'([^']*)'|([^\s"'>]+))""", RegexOption.IGNORE_CASE)
    private val ENTITY = Regex("""&(#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[a-zA-Z]{2,6});""")
    private val NAMED = mapOf("lt" to "<", "gt" to ">", "amp" to "&", "quot" to "\"", "apos" to "'", "nbsp" to " ")
    private const val MAX_DEPTH = 16

    private class Open(val name: String, val style: Style, val link: String?)

    fun runs(html: String): List<Run> {
        val out = ArrayList<Run>()
        val stack = ArrayList<Open>()
        fun add(words: String) {
            if (words.isEmpty()) return
            val styles = stack.mapTo(HashSet()) { it.style }
            val run =
                Run(
                    text = words,
                    bold = Style.BOLD in styles,
                    italic = Style.ITALIC in styles,
                    underline = Style.UNDERLINE in styles,
                    strike = Style.STRIKE in styles,
                    code = Style.CODE in styles,
                    quote = Style.QUOTE in styles,
                    link = stack.lastOrNull { it.style == Style.LINK }?.link,
                )
            val last = out.lastOrNull()
            // Neighbours with the same styles become one run.
            if (last != null && last.copy(text = "") == run.copy(text = "")) out[out.size - 1] = last.copy(text = last.text + words) else out += run
        }
        var at = 0
        for (match in TAG.findAll(html)) {
            add(decode(html.substring(at, match.range.first)))
            at = match.range.last + 1
            val closing = match.groupValues[1].isNotEmpty()
            val name = match.groupValues[2].lowercase()
            if (name == "br") {
                if (!closing) add("\n")
                continue
            }
            val style = TAGS[name] ?: continue // an unknown tag: gone, its words stay
            if (closing) {
                // A closing tag closes the latest open one of its name, and any left open inside it.
                val open = stack.indexOfLast { it.name == name }
                if (open >= 0) while (stack.size > open) stack.removeAt(stack.size - 1)
                continue
            }
            if (stack.size >= MAX_DEPTH) continue
            stack += Open(name, style, if (style == Style.LINK) safeLink(match.groupValues[3]) else null)
        }
        add(decode(html.substring(at)))
        return out
    }

    /** What the text says, without its tags: for an item from a server too old to send a title. */
    fun plain(html: String): String = runs(html).joinToString("") { it.text }

    /** A link's address from a tag's attributes, when it is http, https or mailto; else null. */
    fun safeLink(attributes: String): String? {
        val found = HREF.find(attributes) ?: return null
        val raw = decode(found.groupValues[2].ifEmpty { found.groupValues[3] }.ifEmpty { found.groupValues[4] }).trim()
        if (raw.any { it.isWhitespace() || it.code < 0x20 }) return null
        val scheme = raw.substringBefore(':', "").lowercase()
        return when (scheme) {
            "http", "https" -> raw.takeIf { it.substringAfter(':').startsWith("//") && it.length > scheme.length + 3 }
            "mailto" -> raw.takeIf { it.length > "mailto:".length }
            else -> null // javascript:, data:, intent:, a relative address: words only
        }
    }

    fun decode(text: String): String =
        ENTITY.replace(text) { match ->
            val name = match.groupValues[1]
            if (!name.startsWith("#")) return@replace NAMED[name.lowercase()] ?: match.value
            val point = if (name[1] == 'x' || name[1] == 'X') name.substring(2).toIntOrNull(16) else name.substring(1).toIntOrNull()
            if (point == null || point <= 0 || point > 0x10FFFF || point in 0xD800..0xDFFF) match.value else String(Character.toChars(point))
        }
}
