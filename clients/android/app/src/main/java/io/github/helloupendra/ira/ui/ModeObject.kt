package io.github.helloupendra.ira.ui

import android.os.Build
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlurEffect
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ColorMatrix
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathFillType
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.TileMode
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.layer.GraphicsLayer
import androidx.compose.ui.graphics.layer.drawLayer
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import io.github.helloupendra.ira.core.ModeMath
import kotlin.math.PI
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin

/**
 * Draws Ira's one object (see [ModeMath]): the design engine's draw(), on a Compose canvas.
 * Market's furniture (ticks, a thin ring, two slow arcs), the disc (a blurred conic pearl
 * with its shine and cast shadow when whole; a cyan ring with its glow when its centre is
 * cleared), and the sixty strokes. Brushes, paths and strokes are made once: the gradients
 * are fixed in the drawing's 300 units and moved with the canvas, so a frame makes nothing.
 * The blur needs Android 12; below it the pearl is drawn sharp and the glow as soft rings.
 */
class ModeObjectPainter {
    private val body = Path().apply { fillType = PathFillType.EvenOdd }
    private val body70 = Path().apply { fillType = PathFillType.EvenOdd }
    private val blurs = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S

    private val cyan = Color(0xFF6EE7FF)
    private val thin = Stroke(1f, cap = StrokeCap.Round)
    private val hair = Stroke(0.8f, cap = StrokeCap.Round)
    private val arcWide = Stroke(2.4f, cap = StrokeCap.Round)
    private val arcNarrow = Stroke(1.3f, cap = StrokeCap.Round)

    // The gradients, for a disc of radius 70 at (150, 150); a disc of another size scales them.
    private fun cone(palette: Array<FloatArray>): Brush {
        val c = palette.map { Color(it[0] / 255f, it[1] / 255f, it[2] / 255f) }
        return Brush.sweepGradient(0f to c[0], 0.25f to c[1], 0.5f to c[2], 0.75f to c[3], 1f to c[0], center = CENTRE)
    }

    private val coneCool = cone(ModeMath.PEARL)
    private val coneWarm = cone(ModeMath.WARM)
    private val shine =
        Brush.radialGradient(
            0f to Color.White.copy(alpha = 0.95f),
            0.45f to Color.White.copy(alpha = 0f),
            center = Offset(150 - 70 * 0.34f, 150 - 70 * 0.42f),
            radius = 70 * 0.85f,
        )

    private fun cast(r: Int, g: Int, b: Int): Brush {
        val c = Color(r, g, b)
        // From 0.2 R to 1.5 R below the centre; inside 0.2 R it is solid.
        return Brush.radialGradient(0f to c.copy(alpha = 0.3f), (0.2f / 1.5f) to c.copy(alpha = 0.3f), 1f to c.copy(alpha = 0f), center = Offset(150f, 150 + 70 * 0.3f), radius = 70 * 1.5f)
    }

    private val castCool = cast(180, 150, 255)
    private val castWarm = cast(255, 120, 100)
    private val haze =
        Brush.radialGradient(
            0f to Color(143, 239, 255).copy(alpha = 0.4f),
            0.6f to Color(63, 169, 255).copy(alpha = 0.1f),
            1f to Color(63, 169, 255).copy(alpha = 0f),
            center = CENTRE,
            radius = 70 * 1.35f,
        )
    private val saturate = ColorFilter.colorMatrix(ColorMatrix().apply { setToSaturation(1.15f) })
    private var pearlBlur = 0f
    private var glowBlur = 0f

    /**
     * The object [shape] at time [t] (ms), centred on ([cx], [cy]) with [unit] pixels to one of
     * the drawing's units, at [alpha]. [pearlLayer] and [glowLayer] carry the blurs.
     */
    fun DrawScope.drawObject(
        shape: ModeMath.Shape,
        t: Double,
        warm: Boolean,
        cx: Float,
        cy: Float,
        unit: Float,
        alpha: Float,
        pearlLayer: GraphicsLayer,
        glowLayer: GraphicsLayer,
    ) {
        if (alpha <= 0.004f || unit <= 0f) return
        val left = cx - 150 * unit
        val top = cy - 150 * unit
        val f = shape.furniture
        val d = shape.disc
        val radius = ModeMath.breath(d[0], t)
        val hole = d[1]
        val pearl = d[2]
        val glow = d[3]
        val seen = d[4] * alpha
        body.rewind()
        body.addOval(Rect(150 - radius, 150 - radius, 150 + radius, 150 + radius))
        if (hole > 0.002f) body.addOval(Rect(150 - radius * hole, 150 - radius * hole, 150 + radius * hole, 150 + radius * hole))
        val grow = radius / 70f
        body70.rewind()
        body70.addOval(Rect(80f, 80f, 220f, 220f))
        if (hole > 0.002f) body70.addOval(Rect(150 - 70 * hole, 150 - 70 * hole, 150 + 70 * hole, 150 + 70 * hole))

        withTransform({
            translate(left, top)
            scale(unit, unit, Offset.Zero)
        }) {
            if (f > 0.01f) furniture(f * alpha, t, f)
            if (seen > 0.01f && pearl > 0.01f) {
                scale(grow, grow, CENTRE) { drawRect(if (warm) castWarm else castCool, Offset.Zero, BOX, alpha = (pearl * seen).coerceAtMost(1f)) }
                if (!blurs) pearlBody(warm, t, grow, pearl * seen)
            }
            if (seen > 0.01f && glow > 0.01f) {
                scale(grow, grow, CENTRE) { drawCircle(haze, radius = 70 * 1.35f, center = CENTRE, alpha = (glow * seen).coerceAtMost(1f)) }
                if (!blurs) {
                    for (k in 1..3) drawCircle(cyan, radius = radius * (1 + 0.045f * k), center = CENTRE, style = Stroke(2.4f * k), alpha = 0.16f / k * glow * seen)
                }
            }
        }
        if (blurs && seen > 0.01f && pearl > 0.01f) {
            val sigma = 5 * unit
            if (kotlin.math.abs(sigma - pearlBlur) > 0.25f) {
                pearlBlur = sigma
                pearlLayer.renderEffect = BlurEffect(radiusFor(sigma), radiusFor(sigma), TileMode.Decal)
            }
            pearlLayer.colorFilter = saturate
            pearlLayer.alpha = (pearl * seen).coerceIn(0f, 1f)
            pearlLayer.topLeft = IntOffset(left.toInt(), top.toInt())
            val side = ceil(300 * unit).toInt() + 1
            val dx = left - left.toInt()
            val dy = top - top.toInt()
            pearlLayer.record(IntSize(side, side)) {
                withTransform({
                    translate(dx, dy)
                    scale(unit, unit, Offset.Zero)
                }) { pearlBody(warm, t, grow, 1f) }
            }
            drawLayer(pearlLayer)
        }
        if (seen > 0.01f && glow > 0.01f) {
            if (blurs) {
                // The ring's own light: a blurred copy under it (the design's shadowBlur 12).
                val sigma = 6 * unit
                if (kotlin.math.abs(sigma - glowBlur) > 0.25f) {
                    glowBlur = sigma
                    glowLayer.renderEffect = BlurEffect(radiusFor(sigma), radiusFor(sigma), TileMode.Decal)
                }
                glowLayer.alpha = (glow * seen).coerceIn(0f, 1f)
                glowLayer.topLeft = IntOffset(left.toInt(), top.toInt())
                val side = ceil(300 * unit).toInt() + 1
                val dx = left - left.toInt()
                val dy = top - top.toInt()
                glowLayer.record(IntSize(side, side)) {
                    withTransform({
                        translate(dx, dy)
                        scale(unit, unit, Offset.Zero)
                    }) { drawPath(body, cyan, alpha = 0.9f) }
                }
                drawLayer(glowLayer)
            }
            withTransform({
                translate(left, top)
                scale(unit, unit, Offset.Zero)
            }) { drawPath(body, cyan, alpha = (glow * seen).coerceAtMost(1f)) }
        }
        withTransform({
            translate(left, top)
            scale(unit, unit, Offset.Zero)
        }) { strokes(shape, alpha) }
    }

    /** The pearl itself: a slowly turning cone of colour and its shine, in the disc's shape. */
    private fun DrawScope.pearlBody(warm: Boolean, t: Double, grow: Float, alpha: Float) {
        val turn = (t / 14000 * 2 * PI - 2.6) * 180 / PI
        rotate(turn.toFloat(), CENTRE) { drawPath(body, if (warm) coneWarm else coneCool, alpha = alpha) }
        // The shine's gradient is fixed for radius 70: the disc at 70, scaled to its size now.
        scale(grow, grow, CENTRE) { drawPath(body70, shine, alpha = alpha) }
    }

    /** Market's furniture: ticks, a thin ring and two slow arcs, scaled in from 88 %. */
    private fun DrawScope.furniture(alpha: Float, t: Double, f: Float) {
        val grow = 0.88f + 0.12f * f
        withTransform({ scale(grow, grow, CENTRE) }) {
            for (i in 0 until 72) {
                val a = i / 72.0 * 2 * PI
                val major = i % 6 == 0
                val r0 = if (major) 130.5f else 134f
                val r1 = if (major) 141f else 138f
                val ca = cos(a).toFloat()
                val sa = sin(a).toFloat()
                drawLine(cyan, Offset(150 + r0 * ca, 150 + r0 * sa), Offset(150 + r1 * ca, 150 + r1 * sa), strokeWidth = 1f, cap = StrokeCap.Round, alpha = 0.32f * alpha)
            }
            drawCircle(cyan, radius = 124f, center = CENTRE, style = hair, alpha = 0.26f * alpha)
            var turn = degrees(t / 26000 * 2 * PI)
            arc(127f, turn, 0.9, arcWide, 0.95f * alpha)
            arc(127f, turn + degrees(2.1), 0.35, arcWide, 0.95f * alpha)
            turn = degrees(-t / 38000 * 2 * PI)
            arc(116f, turn, 0.52, arcNarrow, 0.5f * alpha)
            arc(116f, turn + degrees(3.1), 1.05, arcNarrow, 0.5f * alpha)
        }
    }

    private fun DrawScope.arc(radius: Float, start: Float, sweep: Double, style: Stroke, alpha: Float) {
        drawArc(cyan, start, degrees(sweep), false, Offset(150 - radius, 150 - radius), Size(radius * 2, radius * 2), alpha = alpha, style = style)
    }

    /** The sixty strokes, each with its own width, colour and alpha. */
    private fun DrawScope.strokes(shape: ModeMath.Shape, alpha: Float) {
        val s = shape.strokes
        for (i in 0 until ModeMath.N) {
            val o = i * ModeMath.STRIDE
            val a = s[o + 8] * alpha
            if (a < 0.01f) continue
            drawLine(
                Color(s[o + 5] / 255f, s[o + 6] / 255f, s[o + 7] / 255f),
                Offset(s[o], s[o + 1]),
                Offset(s[o + 2], s[o + 3]),
                strokeWidth = s[o + 4],
                cap = StrokeCap.Round,
                alpha = a.coerceAtMost(1f),
            )
        }
    }

    private companion object {
        val CENTRE = Offset(150f, 150f)
        val BOX = Size(300f, 300f)

        fun degrees(radians: Double): Float = (radians * 180 / PI).toFloat()

        /** Android's blur takes a radius, and makes it sigma = 0.57735 r + 0.5: the design's blur is a sigma. */
        fun radiusFor(sigma: Float): Float = max(0f, (sigma - 0.5f) / 0.57735f)
    }
}
