package io.github.helloupendra.ira.core

import kotlin.math.PI
import kotlin.math.floor
import kotlin.math.pow

/**
 * Ira's object and the change between its three shapes: a port of the approved design's
 * engine.js (private design folder, 29 Nov 2026), number for number.
 *
 * One object: sixty short strokes and one disc, in a 300-unit square.
 *   Sukoon  the disc is a soft pearl; the strokes rest, unseen, on its edge.
 *   Market  the disc's centre clears and its edge is the ring; the strokes stand round it as level bars.
 *   Kaam    the disc lets go; the strokes are combed straight into five bars.
 *
 * Everything is a function of (from, to, milliseconds). The shapes are written into
 * [Shape]s made once, so drawing a frame makes nothing new. [level] (0 to 1, the voice) is
 * this app's own addition: at 0 every number is the design's.
 */
object ModeMath {
    const val N = 60

    /** One change, start to finish (ms); the object's own change; the new background's spread. */
    const val T = 900
    const val T_OBJECT = 760
    const val T_BACKGROUND = 700

    /** Old content leaves; new content arrives from, one block after another, each taking. */
    const val T_OUT = 180
    const val T_IN_FROM = 280
    const val T_IN_STEP = 50
    const val T_IN = 320

    /** The cross-fade when the phone asks for less motion. */
    const val T_REDUCED = 220

    /** Floats per stroke: x1, y1, x2, y2, width, red, green, blue, alpha. */
    const val STRIDE = 9

    private const val TAU = PI * 2

    val PEARL = arrayOf(floatArrayOf(255f, 177f, 153f), floatArrayOf(201f, 167f, 255f), floatArrayOf(127f, 216f, 208f), floatArrayOf(255f, 217f, 168f))

    /** The pearl during an urgent alert. */
    val WARM = arrayOf(floatArrayOf(255f, 122f, 104f), floatArrayOf(255f, 176f, 120f), floatArrayOf(255f, 96f, 128f), floatArrayOf(255f, 205f, 160f))
    val CYAN = floatArrayOf(110f, 231f, 255f)
    val GREEN = floatArrayOf(126f, 231f, 135f)
    private val BAR = doubleArrayOf(0.42, 0.72, 1.0, 0.72, 0.42)

    /** How much of the 300-unit drawing each shape fills, so a dock can say how big the object is. */
    fun extent(mode: IraMode): Float =
        when (mode) {
            IraMode.SUKOON -> 140f
            IraMode.MARKET -> 284f
            IraMode.KAAM -> 156f
        }

    fun clamp(x: Double): Double = if (x < 0) 0.0 else if (x > 1) 1.0 else x

    fun lerp(a: Double, b: Double, t: Double): Double = a + (b - a) * t

    fun ease(t: Double): Double = if (t < 0.5) 4 * t * t * t else 1 - (-2 * t + 2).pow(3) / 2

    fun wobble(i: Int, t: Double): Double = 0.5 + 0.5 * StrictMath.sin(t / 230 + i * 1.7) * StrictMath.sin(t / 410 + i * 0.63)

    private fun angle(i: Int): Double = i.toDouble() / N * TAU - PI / 2

    /**
     * Strokes ranked left to right, so the ring combs sideways into the five bars. StrictMath
     * is the same fdlibm a browser's Math uses, so the ties fall exactly as in the design.
     */
    val RANK: IntArray =
        run {
            val order = (0 until N).sortedWith { a, b ->
                val d = StrictMath.cos(angle(a)) - StrictMath.cos(angle(b))
                val e = if (d != 0.0) d else StrictMath.sin(angle(a)) - StrictMath.sin(angle(b))
                if (e < 0) -1 else if (e > 0) 1 else 0
            }
            IntArray(N).also { out -> order.forEachIndexed { place, stroke -> out[stroke] = place } }
        }

    /** The object at one moment: strokes ([STRIDE] floats each), the disc and Market's furniture. */
    class Shape {
        val strokes = FloatArray(N * STRIDE)

        /** Radius, how much of its centre is cleared, pearl, glow, alpha. */
        val disc = FloatArray(5)
        var furniture = 0f

        fun copyFrom(other: Shape) {
            other.strokes.copyInto(strokes)
            other.disc.copyInto(disc)
            furniture = other.furniture
        }
    }

    /** The object in one mode at time [t] (ms), into [out]. */
    fun shape(mode: IraMode, t: Double, warm: Boolean, out: Shape, level: Float = 0f) {
        val palette = if (warm) WARM else PEARL
        val voice = level.coerceIn(0f, 1f).toDouble()
        val s = out.strokes
        for (i in 0 until N) {
            val a = angle(i)
            val ca = StrictMath.cos(a)
            val sa = StrictMath.sin(a)
            val o = i * STRIDE
            when (mode) {
                IraMode.MARKET -> {
                    val outer = 92 + 16 * wobble(i, t) * (1 + 1.4 * voice)
                    put(s, o, 150 + 84 * ca, 150 + 84 * sa, 150 + outer * ca, 150 + outer * sa, 2.4, CYAN, 0.95)
                }
                IraMode.KAAM -> {
                    val bar = RANK[i] / 12
                    var height = 150 * BAR[bar] * (0.72 + 0.28 * wobble(bar * 5 + 1, t))
                    if (voice > 0) height *= 1 + 0.3 * voice * (0.5 + 0.5 * StrictMath.sin(t / 90 + bar * 1.3))
                    val x = 150 + (bar - 2) * 32 + (RANK[i] % 12 - 5.5) * 1.9
                    put(s, o, x, 150 - height / 2, x, 150 + height / 2, 2.3, GREEN, 1.0)
                }
                IraMode.SUKOON -> {
                    put(s, o, 150 + 67 * ca, 150 + 67 * sa, 150 + 67 * ca, 150 + 67 * sa, 2.4, null, 0.0)
                    around(palette, i.toDouble() / N, s, o + 5)
                }
            }
        }
        val d = out.disc
        when (mode) {
            IraMode.SUKOON -> disc(d, 70f * (1 + 0.05f * voice.toFloat()), 0f, 1f, 0f, 1f)
            IraMode.MARKET -> disc(d, 70f, 0.955f, 0f, 1f, 1f)
            IraMode.KAAM -> disc(d, 60f, 0.9f, 0f, 0f, 0f)
        }
        out.furniture = if (mode == IraMode.MARKET) 1f else 0f
    }

    /** Part of the way ([p], 0 to 1) from [a] to [b], into [out]. The strokes go in a wave, left to right. */
    fun blend(a: Shape, b: Shape, p: Double, out: Shape) {
        if (p <= 0) return out.copyFrom(a)
        if (p >= 1) return out.copyFrom(b)
        val e = ease(p)
        val sa = a.strokes
        val sb = b.strokes
        val so = out.strokes
        for (i in 0 until N) {
            val q = ease(clamp(p * 1.4 - 0.4 * RANK[i] / N)).toFloat()
            val o = i * STRIDE
            for (k in 0 until STRIDE) so[o + k] = sa[o + k] + (sb[o + k] - sa[o + k]) * q
        }
        // The disc. While it is thick it keeps the pearl's colours; it takes the ring's colour only once
        // it is thin. It appears in the first half of a change and goes in the second, and a side that is
        // not there borrows the other side's colours, so nothing changes colour while it fades.
        val da = a.disc
        val db = b.disc
        val opening = db[1] >= da[1]
        val appearing = db[4] >= da[4]
        val hole = ease(clamp(if (opening) p / 0.7 else (p - 0.3) / 0.7))
        val colour = ease(clamp(if (opening) (p - 0.3) / 0.6 else p / 0.6))
        val seen = ease(clamp(if (appearing) p / 0.5 else (p - 0.5) / 0.5))
        val pearlA = if (da[4] == 0f) db[2] else da[2]
        val glowA = if (da[4] == 0f) db[3] else da[3]
        val pearlB = if (db[4] == 0f) da[2] else db[2]
        val glowB = if (db[4] == 0f) da[3] else db[3]
        val d = out.disc
        d[0] = lerp(da[0].toDouble(), db[0].toDouble(), e).toFloat()
        d[1] = lerp(da[1].toDouble(), db[1].toDouble(), hole).toFloat()
        d[2] = lerp(pearlA.toDouble(), pearlB.toDouble(), colour).toFloat()
        d[3] = lerp(glowA.toDouble(), glowB.toDouble(), colour).toFloat()
        d[4] = lerp(da[4].toDouble(), db[4].toDouble(), seen).toFloat()
        out.furniture = lerp(a.furniture.toDouble(), b.furniture.toDouble(), e).toFloat()
    }

    /** The disc's radius as drawn at [t]: it breathes by 1.2 %. */
    fun breath(radius: Float, t: Double): Float = (radius * (1 + 0.012 * StrictMath.sin(t / 900))).toFloat()

    // The timings of one change, by milliseconds into it.

    /** How far the object has changed shape and travelled (before easing). */
    fun objectProgress(ms: Double): Double = clamp(ms / T_OBJECT)

    /** How far the new background has spread (eased). */
    fun background(ms: Double): Double = ease(clamp(ms / T_BACKGROUND))

    /** The old content's opacity: gone in [T_OUT]. */
    fun leaving(ms: Double): Double = 1 - clamp(ms / T_OUT)

    /** Block [index] of the new content: from [T_IN_FROM], [T_IN_STEP] apart, [T_IN] each. */
    fun arriving(ms: Double, index: Int): Double = ease(clamp((ms - T_IN_FROM - T_IN_STEP * index) / T_IN))

    /** With less motion: the old object fades out in the first half, the new one in during the second. */
    fun reducedObject(ms: Double): Double = if (ms < T_REDUCED / 2.0) 1 - ms / (T_REDUCED / 2.0) else clamp((ms - T_REDUCED / 2.0) / (T_REDUCED / 2.0))

    private fun put(s: FloatArray, o: Int, x1: Double, y1: Double, x2: Double, y2: Double, width: Double, colour: FloatArray?, alpha: Double) {
        s[o] = x1.toFloat()
        s[o + 1] = y1.toFloat()
        s[o + 2] = x2.toFloat()
        s[o + 3] = y2.toFloat()
        s[o + 4] = width.toFloat()
        if (colour != null) {
            s[o + 5] = colour[0]
            s[o + 6] = colour[1]
            s[o + 7] = colour[2]
        }
        s[o + 8] = alpha.toFloat()
    }

    private fun disc(d: FloatArray, radius: Float, hole: Float, pearl: Float, glow: Float, alpha: Float) {
        d[0] = radius
        d[1] = hole
        d[2] = pearl
        d[3] = glow
        d[4] = alpha
    }

    /** A colour [f] of the way round [palette], into [out] at [at]. */
    private fun around(palette: Array<FloatArray>, f: Double, out: FloatArray, at: Int) {
        val x = f * palette.size
        val i = floor(x).toInt() % palette.size
        val c0 = palette[i]
        val c1 = palette[(i + 1) % palette.size]
        val t = (x - floor(x)).toFloat()
        for (k in 0 until 3) out[at + k] = c0[k] + (c1[k] - c0[k]) * t
    }
}
