package io.github.helloupendra.ira.core

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

/** The port against numbers printed by the design's own engine.js (node, 29 Nov 2026). */
class ModeMathTest {
    private val t = 4200.0

    private fun shape(mode: IraMode, at: Double = t, warm: Boolean = false) = ModeMath.Shape().also { ModeMath.shape(mode, at, warm, it) }

    private fun stroke(s: ModeMath.Shape, i: Int) = s.strokes.copyOfRange(i * ModeMath.STRIDE, (i + 1) * ModeMath.STRIDE)

    private fun assertStroke(expected: DoubleArray, s: ModeMath.Shape, i: Int) {
        val got = stroke(s, i)
        for (k in expected.indices) assertEquals("stroke $i, value $k", expected[k], got[k].toDouble(), 2e-3)
    }

    @Test
    fun `the strokes are ranked exactly as in the design`() {
        val design =
            intArrayOf(
                29, 31, 34, 35, 38, 39, 41, 44, 45, 47, 49, 51, 53, 55, 57, 59, 58, 56, 54, 52, 50, 48, 46, 43, 42, 40, 37, 36, 33, 32,
                30, 28, 26, 23, 22, 20, 18, 16, 13, 12, 10, 8, 6, 4, 2, 0, 1, 3, 5, 7, 9, 11, 14, 15, 17, 19, 21, 24, 25, 27,
            )
        assertArrayEquals(design, ModeMath.RANK)
    }

    @Test
    fun `wobble and ease`() {
        assertEquals(0.08677109710822417, ModeMath.wobble(7, 4200.0), 1e-12)
        assertEquals(0.5, ModeMath.wobble(0, 0.0), 1e-12)
        assertEquals(0.5530332195569018, ModeMath.wobble(33, 12345.5), 1e-12)
        assertEquals(0.0625, ModeMath.ease(0.25), 1e-12)
        assertEquals(0.5, ModeMath.ease(0.5), 1e-12)
        assertEquals(0.968, ModeMath.ease(0.8), 1e-12)
    }

    @Test
    fun `each mode's shape`() {
        // x1, y1, x2, y2, width, red, green, blue, alpha
        assertStroke(doubleArrayOf(206.207, 87.5758, 212.489, 80.5989, 2.4, 110.0, 231.0, 255.0, 0.95), shape(IraMode.MARKET), 7)
        assertStroke(doubleArrayOf(216.85, 120.5997, 216.85, 179.4003, 2.3, 126.0, 231.0, 135.0, 1.0), shape(IraMode.KAAM), 13)
        assertStroke(doubleArrayOf(94.55, 120.37, 94.55, 179.63, 2.3, 126.0, 231.0, 135.0, 1.0), shape(IraMode.KAAM, 12345.5), 40)
        assertStroke(doubleArrayOf(208.0237, 183.5, 208.0237, 183.5, 2.4, 176.3333, 183.3333, 239.3333, 0.0), shape(IraMode.SUKOON), 20)
        assertStroke(doubleArrayOf(208.0237, 183.5, 208.0237, 183.5, 2.4, 255.0, 149.3333, 122.6667, 0.0), shape(IraMode.SUKOON, warm = true), 20)
        assertArrayEquals(floatArrayOf(70f, 0f, 1f, 0f, 1f), shape(IraMode.SUKOON).disc, 0f)
        assertArrayEquals(floatArrayOf(70f, 0.955f, 0f, 1f, 1f), shape(IraMode.MARKET).disc, 0f)
        assertArrayEquals(floatArrayOf(60f, 0.9f, 0f, 0f, 0f), shape(IraMode.KAAM).disc, 0f)
        assertEquals(1f, shape(IraMode.MARKET).furniture)
        assertEquals(0f, shape(IraMode.KAAM).furniture)
    }

    @Test
    fun `the voice only moves the object when there is one`() {
        val quiet = ModeMath.Shape().also { ModeMath.shape(IraMode.KAAM, t, false, it, level = 0f) }
        assertArrayEquals(shape(IraMode.KAAM).strokes, quiet.strokes, 0f)
        val loud = ModeMath.Shape().also { ModeMath.shape(IraMode.SUKOON, t, false, it, level = 1f) }
        assertEquals(73.5f, loud.disc[0], 1e-4f)
    }

    private fun assertBlend(from: IraMode, to: IraMode, p: Double, disc: DoubleArray, furniture: Double, stroke33: DoubleArray) {
        val out = ModeMath.Shape()
        ModeMath.blend(shape(from), shape(to), p, out)
        for (k in disc.indices) assertEquals("$from→$to at $p, disc $k", disc[k], out.disc[k].toDouble(), 2e-4)
        assertEquals(furniture, out.furniture.toDouble(), 2e-4)
        assertStroke(stroke33, out, 33)
    }

    @Test
    fun `the six changes, halfway and on the way`() {
        assertBlend(IraMode.SUKOON, IraMode.MARKET, 0.5, doubleArrayOf(70.0, 0.8659, 0.8519, 0.1481, 1.0), 0.5,
            doubleArrayOf(126.0003, 223.8636, 122.4007, 234.9419, 2.4, 125.8753, 225.4846, 234.5037, 0.596))
        assertBlend(IraMode.MARKET, IraMode.KAAM, 0.5, doubleArrayOf(65.0, 0.9499, 0.0, 1.0, 1.0), 0.5,
            doubleArrayOf(126.8075, 151.5116, 124.6693, 214.612, 2.3373, 120.0374, 231.0, 179.7192, 0.9814))
        assertBlend(IraMode.KAAM, IraMode.SUKOON, 0.25, doubleArrayOf(60.625, 0.9, 1.0, 0.0, 0.5), 0.0,
            doubleArrayOf(128.4757, 108.2625, 128.4757, 195.6151, 2.303, 126.8093, 230.5497, 136.9777, 0.9696))
        assertBlend(IraMode.KAAM, IraMode.SUKOON, 0.75, doubleArrayOf(69.375, 0.164, 1.0, 0.0, 1.0), 0.0,
            doubleArrayOf(129.2921, 213.2407, 129.2921, 213.6384, 2.3996, 152.4826, 216.2653, 199.7131, 0.0044))
        assertBlend(IraMode.SUKOON, IraMode.KAAM, 0.4, doubleArrayOf(67.44, 0.6166, 1.0, 0.0, 1.0), 0.0,
            doubleArrayOf(129.0683, 184.4607, 129.0683, 208.6973, 2.3731, 145.4442, 220.1814, 182.5141, 0.269))
        assertBlend(IraMode.MARKET, IraMode.SUKOON, 0.6, doubleArrayOf(70.0, 0.6543, 1.0, 0.0, 1.0), 0.256,
            doubleArrayOf(128.6494, 215.7102, 127.9434, 217.8832, 2.4, 147.3581, 218.0211, 206.7677, 0.1169))
    }

    @Test
    fun `a change starts where it was and ends where it goes`() {
        val out = ModeMath.Shape()
        ModeMath.blend(shape(IraMode.SUKOON), shape(IraMode.KAAM), 0.0, out)
        assertArrayEquals(shape(IraMode.SUKOON).strokes, out.strokes, 0f)
        ModeMath.blend(shape(IraMode.SUKOON), shape(IraMode.KAAM), 1.0, out)
        assertArrayEquals(shape(IraMode.KAAM).disc, out.disc, 0f)
    }

    @Test
    fun `the change's timings`() {
        assertEquals(1.0, ModeMath.objectProgress(760.0), 0.0)
        assertEquals(0.5, ModeMath.background(350.0), 1e-9)
        assertEquals(0.0, ModeMath.leaving(180.0), 0.0)
        assertEquals(0.5, ModeMath.leaving(90.0), 1e-9)
        // The first new block starts at 280 ms, the next 50 ms later, each taking 320 ms.
        assertEquals(0.0, ModeMath.arriving(280.0, 0), 0.0)
        assertEquals(0.5, ModeMath.arriving(440.0, 0), 1e-9)
        assertEquals(0.0, ModeMath.arriving(330.0, 1), 0.0)
        assertEquals(1.0, ModeMath.arriving(900.0, 5), 0.0)
        // Less motion: out by 110 ms, in by 220.
        assertEquals(0.5, ModeMath.reducedObject(55.0), 1e-9)
        assertEquals(0.5, ModeMath.reducedObject(165.0), 1e-9)
        assertEquals(1.0, ModeMath.reducedObject(220.0), 0.0)
        assertEquals(140f, ModeMath.extent(IraMode.SUKOON))
        assertEquals(284f, ModeMath.extent(IraMode.MARKET))
        assertEquals(156f, ModeMath.extent(IraMode.KAAM))
        assertEquals(70.0, ModeMath.breath(70f, 0.0).toDouble(), 1e-6)
    }
}
