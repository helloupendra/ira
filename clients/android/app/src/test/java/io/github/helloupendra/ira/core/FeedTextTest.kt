package io.github.helloupendra.ira.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FeedTextTest {
    private fun text(html: String) = FeedText.runs(html).joinToString("") { it.text }

    @Test
    fun `telegram's tags become styles`() {
        val runs = FeedText.runs("<b>BUY</b> 2 lots at <code>112.5</code>, <i>soft</i> <u>under</u> <s>gone</s> <blockquote>said</blockquote>")
        assertEquals(FeedText.Run("BUY", bold = true), runs[0])
        assertEquals(FeedText.Run(" 2 lots at "), runs[1])
        assertEquals(FeedText.Run("112.5", code = true), runs[2])
        assertTrue(runs.any { it.text == "soft" && it.italic })
        assertTrue(runs.any { it.text == "under" && it.underline })
        assertTrue(runs.any { it.text == "gone" && it.strike })
        assertTrue(runs.any { it.text == "said" && it.quote })
        // The other spellings of the same tags.
        assertTrue(FeedText.runs("<strong>a</strong>").single().bold)
        assertTrue(FeedText.runs("<em>a</em>").single().italic)
        assertTrue(FeedText.runs("<ins>a</ins>").single().underline)
        assertTrue(FeedText.runs("<del>a</del>").single().strike)
        assertTrue(FeedText.runs("<pre>a</pre>").single().code)
    }

    @Test
    fun `tags nest, and a closing tag closes what was left open inside it`() {
        val runs = FeedText.runs("<b>bold <i>both</b> plain")
        assertEquals(FeedText.Run("bold ", bold = true), runs[0])
        assertEquals(FeedText.Run("both", bold = true, italic = true), runs[1])
        assertEquals(FeedText.Run(" plain"), runs[2])
        // A closing tag nobody opened changes nothing.
        assertEquals(listOf(FeedText.Run("a b")), FeedText.runs("a </b>b"))
        // Neighbours in the same style are one run.
        assertEquals(listOf(FeedText.Run("ab", bold = true)), FeedText.runs("<b>a</b><b>b</b>"))
    }

    @Test
    fun `any other tag goes and its words stay, so nothing is ever HTML`() {
        assertEquals("alert(1) hi", text("<script>alert(1)</script> hi"))
        assertEquals("x", text("<img src=x onerror=alert(1)>x"))
        assertEquals("click", text("<div onclick=\"steal()\">click</div>"))
        assertEquals("a\nb", text("a<br>b"))
        assertEquals("a\nb", text("a<br/>b"))
        assertTrue(FeedText.runs("<iframe src=\"https://evil.example\">in</iframe>").none { it.link != null })
        // A tag left open at the end styles only what follows it.
        assertEquals(listOf(FeedText.Run("a"), FeedText.Run("b", bold = true)), FeedText.runs("a<b>b"))
        // Text that only looks like a tag stays as written.
        assertEquals("2 < 3 and 5 > 4", text("2 < 3 and 5 > 4"))
    }

    @Test
    fun `links keep only http, https and mailto`() {
        assertEquals("https://example.com/run/7", FeedText.runs("<a href=\"https://example.com/run/7\">run</a>").single().link)
        assertEquals("http://example.com", FeedText.runs("<a href='http://example.com'>x</a>").single().link)
        assertEquals("mailto:a@example.com", FeedText.runs("<a href=mailto:a@example.com>mail</a>").single().link)
        for (bad in listOf("javascript:alert(1)", "JavaScript:alert(1)", "data:text/html,hi", "intent://x#Intent;end", "/relative", "file:///sdcard/x", "https:evil", "")) {
            val runs = FeedText.runs("<a href=\"$bad\">words</a>")
            assertEquals(bad, "words", runs.joinToString("") { it.text })
            assertNull(bad, runs.single().link)
        }
        // An address spelled with entities is read as the address it spells.
        assertNull(FeedText.runs("<a href=\"&#106;avascript:alert(1)\">x</a>").single().link)
        // No href at all: words only.
        assertNull(FeedText.runs("<a>x</a>").single().link)
        // A link's words keep their other styles.
        val inside = FeedText.runs("<b><a href=\"https://example.com\">go</a></b>").single()
        assertTrue(inside.bold)
        assertEquals("https://example.com", inside.link)
    }

    @Test
    fun `entities become characters, broken ones stay as written`() {
        assertEquals("P&L < 0 > \"x\" 'y'", text("P&amp;L &lt; 0 &gt; &quot;x&quot; &apos;y&apos;"))
        assertEquals("₹ 😀", text("&#8377; &#x1F600;"))
        assertEquals("&bogus; &#0; &#xD800;", text("&bogus; &#0; &#xD800;"))
    }

    @Test
    fun `deep nesting stops styling, never the words`() {
        val deep = "<b>".repeat(40) + "deep" + "</b>".repeat(40)
        assertEquals("deep", text(deep))
    }

    @Test
    fun `plain is the words without tags`() {
        assertEquals("📈 BUY NIFTY\nat 112.5", FeedText.plain("📈 <b>BUY</b> NIFTY\nat <code>112.5</code>"))
    }
}
