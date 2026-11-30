package io.github.helloupendra.ira.ui

import android.provider.Settings
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameMillis
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.rememberGraphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import io.github.helloupendra.ira.core.IraMode
import io.github.helloupendra.ira.core.ModeMath
import kotlin.math.hypot
import kotlin.math.max

/**
 * One screen, three moods: the stage that holds Ira's object, a paper for each mode, and the
 * content of the mode on screen. A change is never a screen swap: the object changes shape
 * and travels to its new dock, the new paper spreads from it in a soft circle, the old
 * content leaves in 180 ms and the new rises block by block from 280 ms (engine.js, Stage).
 * With animations off ("Remove animations"), a change is a 220 ms cross-fade and the object
 * stands still between changes.
 */
@Stable
class ModeStage(initial: IraMode) {
    /** The mode a change comes from, and the mode on screen (or going to be). */
    var from by mutableStateOf(initial)
        private set
    var to by mutableStateOf(initial)
        private set

    /** A change is playing: both modes' content is on screen. */
    var changing by mutableStateOf(false)
        private set
    var reduced by mutableStateOf(false)
        private set

    /** Milliseconds into the change; the change's length or more at rest. Read while drawing. */
    val ms = mutableDoubleStateOf(ModeMath.T.toDouble())

    /** The clock the object breathes by (ms). Read while drawing. */
    val clock = mutableDoubleStateOf(0.0)

    /** The voice, 0 to 1, smoothed: the object moves with it. */
    val level = mutableFloatStateOf(0f)
    var targetLevel by mutableFloatStateOf(0f)

    /** An urgent alert: the pearl and Sukoon's paper turn warm. */
    var warm by mutableStateOf(false)

    private val docks = Array(IraMode.entries.size) { mutableStateOf<Rect?>(null) }
    private var began = -1L
    private var waited = 0

    val length: Int
        get() = if (reduced) ModeMath.T_REDUCED else ModeMath.T

    /** Play the change to [mode] (from the mode on screen, even mid-change, as the design does). */
    fun go(mode: IraMode, lessMotion: Boolean) {
        if (mode == to && !changing) return
        from = to
        to = mode
        reduced = lessMotion
        began = -1
        ms.doubleValue = 0.0
        changing = from != to
        waited = 0
    }

    /** Show [mode] at once, with no change played (an opening). */
    fun jump(mode: IraMode) {
        from = mode
        to = mode
        changing = false
        ms.doubleValue = ModeMath.T.toDouble()
    }

    fun frame(now: Long) {
        clock.doubleValue = now.toDouble()
        val target = targetLevel
        val current = level.floatValue
        if (current != target) level.floatValue = if (kotlin.math.abs(target - current) < 0.01f) target else current + (target - current) * 0.25f
        if (!changing) return
        if (began < 0) {
            // The new mode's content is composed and laid out after this frame's callbacks, and that
            // frame can be a long one: the clock starts on the frame after it, so the change never jumps.
            waited++
            if (waited < 2 || (docks[to.ordinal].value == null && waited < 6)) return
            began = now
        }
        val m = (now - began).toDouble()
        if (m >= length) {
            ms.doubleValue = length.toDouble()
            from = to
            changing = false
        } else {
            ms.doubleValue = m
        }
    }

    fun dock(mode: IraMode): Rect? = docks[mode.ordinal].value

    fun dock(mode: IraMode, bounds: Rect) {
        if (docks[mode.ordinal].value != bounds) docks[mode.ordinal].value = bounds
    }

    /**
     * The object rests at the end of a category's field, for every mode: when the field goes,
     * so do those docks, and each mode's content says again where its own is.
     */
    fun forgetDocks() {
        for (dock in docks) dock.value = null
    }

    /** How far the new paper has come (0 to 1). */
    fun paper(): Double = if (!changing) 1.0 else if (reduced) ModeMath.clamp(ms.doubleValue / ModeMath.T_REDUCED) else ModeMath.background(ms.doubleValue)
}

/** Whether the person turned animations off (Settings, Accessibility): read at each change. */
fun lessMotion(context: android.content.Context): Boolean =
    Settings.Global.getFloat(context.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f

/**
 * The stage's clock: every frame while a change plays or the voice moves the object, else
 * 30 times a second for the breathing, and nothing at all while the screen is not in front
 * or animations are off.
 */
@Composable
fun StageClock(stage: ModeStage) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val state by lifecycle.currentStateAsState()
    val visible = state.isAtLeast(Lifecycle.State.STARTED)
    val still = remember(state) { lessMotion(context) }
    val busy = stage.changing || stage.targetLevel > 0f
    LaunchedEffect(visible, still, busy) {
        if (!visible) return@LaunchedEffect
        var last = 0L
        withFrameMillis { stage.frame(it) }
        if (still && !busy) {
            stage.level.floatValue = stage.targetLevel
            return@LaunchedEffect
        }
        while (true) {
            withFrameMillis { now ->
                if (busy || stage.changing || now - last >= 33) {
                    last = now
                    stage.frame(now)
                }
            }
        }
    }
}

/** Where a mode's object rests: an empty box of the object's size, reporting where it is. */
@Composable
fun Dock(stage: ModeStage, mode: IraMode, size: Dp, modifier: Modifier = Modifier) {
    Spacer(modifier.size(size).onGloballyPositioned { stage.dock(mode, it.boundsInRoot()) })
}

/** What a mode's content is doing in a change. */
enum class LayerRole { REST, IN, OUT }

/**
 * One block of a mode's content: it leaves with the old content, or rises with the new, the
 * [index]th of its mode's blocks. [move] false for a block that holds a dock (it fades only,
 * so the dock it reports stays where it is).
 */
fun Modifier.block(stage: ModeStage, role: LayerRole, index: Int, move: Boolean = true): Modifier =
    if (role == LayerRole.REST) {
        this
    } else {
        this.graphicsLayer {
            val ms = stage.ms.doubleValue
            val done = !stage.changing
            val q =
                when {
                    done -> if (role == LayerRole.IN) 1.0 else 0.0
                    stage.reduced -> ModeMath.clamp(ms / ModeMath.T_REDUCED).let { if (role == LayerRole.IN) it else 1 - it }
                    role == LayerRole.OUT -> ModeMath.leaving(ms)
                    else -> ModeMath.arriving(ms, index)
                }
            alpha = q.toFloat()
            translationY =
                if (!move || stage.reduced || done) {
                    0f
                } else if (role == LayerRole.OUT) {
                    -6.dp.toPx() * (1 - q.toFloat())
                } else {
                    12.dp.toPx() * (1 - q.toFloat())
                }
        }
    }

/** The look of each mode's paper, ink and the switcher. */
object ModeLook {
    val sukoonPaper = Color.White
    val kaamPaper = Color(0xFF0A0D0B)
    val marketPaper = Color(0xFF060B14)

    fun paper(mode: IraMode): Color =
        when (mode) {
            IraMode.SUKOON -> sukoonPaper
            IraMode.KAAM -> kaamPaper
            IraMode.MARKET -> marketPaper
        }

    fun ink(mode: IraMode): Color =
        when (mode) {
            IraMode.SUKOON -> Color(0xFF111113)
            IraMode.KAAM -> Color(0xFFCFE3D4)
            IraMode.MARKET -> Color(0xFFDFF3FF)
        }

    fun dark(mode: IraMode): Boolean = mode != IraMode.SUKOON
}

/**
 * The papers: the old mode's underneath, and the new one spreading from the travelling
 * object in a soft circle (60 dp of feather in the design's 300-px phone), or fading in
 * with less motion. Sukoon's top turns warm during an urgent alert.
 */
@Composable
fun Papers(stage: ModeStage, warmth: () -> Float, modifier: Modifier = Modifier) {
    Canvas(modifier.fillMaxSize()) {
        val changing = stage.changing
        val ms = stage.ms.doubleValue
        val to = stage.to
        val from = stage.from
        val warm = warmth()
        if (!changing) {
            paper(to, warm)
            return@Canvas
        }
        paper(from, warm)
        val b = stage.paper().toFloat()
        if (stage.reduced) {
            drawContext.canvas.saveLayer(Rect(Offset.Zero, size), androidx.compose.ui.graphics.Paint().apply { alpha = b })
            paper(to, warm)
            drawContext.canvas.restore()
            return@Canvas
        }
        // Where the object is now, on its way from one dock to the other.
        val a = stage.dock(from)?.center ?: Offset(size.width / 2, size.height / 3)
        val z = stage.dock(to)?.center ?: a
        val travelled = ModeMath.ease(ModeMath.objectProgress(ms)).toFloat()
        val centre = Offset(a.x + (z.x - a.x) * travelled, a.y + (z.y - a.y) * travelled)
        val k = size.width / 300f
        val reach = b * 780 * k
        val far = max(hypot(centre.x, centre.y), max(hypot(size.width - centre.x, centre.y), max(hypot(centre.x, size.height - centre.y), hypot(size.width - centre.x, size.height - centre.y))))
        if (reach - 60 * k >= far) {
            paper(to, warm)
            return@Canvas
        }
        if (reach <= 0f) return@Canvas
        drawContext.canvas.saveLayer(Rect(Offset.Zero, size), androidx.compose.ui.graphics.Paint())
        paper(to, warm)
        val solid = (max(0f, reach - 60 * k) / reach).coerceIn(0f, 0.999f)
        drawRect(
            Brush.radialGradient(0f to Color.Black, solid to Color.Black, 1f to Color.Transparent, center = centre, radius = reach),
            blendMode = BlendMode.DstIn,
        )
        drawContext.canvas.restore()
    }
}

private val sukoonWarm = Color(0xFFFFE1DC)
private val marketGlow = Color(0xFF0E2238)

/** One mode's paper over the whole canvas. */
private fun DrawScope.paper(mode: IraMode, warm: Float) {
    when (mode) {
        IraMode.SUKOON -> {
            drawRect(ModeLook.sukoonPaper)
            if (warm > 0f) {
                // radial-gradient(130% 55% at 50% 0%, #ffe1dc 0%, #fff 62%)
                val rx = size.width * 1.3f
                val ry = size.height * 0.55f
                scale(1f, ry / rx, Offset(size.width / 2, 0f)) {
                    drawRect(
                        Brush.radialGradient(0f to sukoonWarm, 0.62f to sukoonWarm.copy(alpha = 0f), center = Offset(size.width / 2, 0f), radius = rx),
                        topLeft = Offset(0f, 0f),
                        size = Size(size.width, size.height * rx / ry),
                        alpha = warm,
                    )
                }
            }
        }
        IraMode.KAAM -> drawRect(ModeLook.kaamPaper)
        IraMode.MARKET -> {
            // radial-gradient(120% 60% at 50% 30%, #0e2238 0%, #060b14 62%)
            drawRect(ModeLook.marketPaper)
            val rx = size.width * 1.2f
            val ry = size.height * 0.6f
            val cy = size.height * 0.3f
            scale(1f, ry / rx, Offset(size.width / 2, cy)) {
                val top = cy - (cy) * rx / ry
                drawRect(
                    Brush.radialGradient(0f to marketGlow, 0.62f to ModeLook.marketPaper, center = Offset(size.width / 2, cy), radius = rx),
                    topLeft = Offset(0f, top),
                    size = Size(size.width, size.height * rx / ry),
                )
            }
        }
    }
}

/**
 * Ira's object over the whole stage: drawn at its dock, or on its way between two docks
 * while a change plays. It takes no touches.
 */
@Composable
fun StageObject(stage: ModeStage, modifier: Modifier = Modifier) {
    val painter = remember { ModeObjectPainter() }
    val a = remember { ModeMath.Shape() }
    val b = remember { ModeMath.Shape() }
    val mixed = remember { ModeMath.Shape() }
    val pearl = rememberGraphicsLayer()
    val glow = rememberGraphicsLayer()
    Canvas(modifier.fillMaxSize()) {
        val t = stage.clock.doubleValue
        val ms = stage.ms.doubleValue
        val warm = stage.warm
        val level = stage.level.floatValue
        val from = stage.from
        val to = stage.to
        val goal = stage.dock(to) ?: stage.dock(from) ?: return@Canvas
        val goalUnit = goal.width / ModeMath.extent(if (stage.dock(to) != null) to else from)
        if (!stage.changing) {
            ModeMath.shape(to, t, warm, a, level)
            with(painter) { drawObject(a, t, warm, goal.center.x, goal.center.y, goalUnit, 1f, pearl, glow) }
            return@Canvas
        }
        val start = stage.dock(from) ?: goal
        val startUnit = start.width / ModeMath.extent(if (stage.dock(from) != null) from else to)
        if (stage.reduced) {
            val first = ms < ModeMath.T_REDUCED / 2.0
            val at = if (first) start else goal
            ModeMath.shape(if (first) from else to, t, warm, a, level)
            with(painter) { drawObject(a, t, warm, at.center.x, at.center.y, if (first) startUnit else goalUnit, ModeMath.reducedObject(ms).toFloat(), pearl, glow) }
            return@Canvas
        }
        val p = ModeMath.objectProgress(ms)
        val e = ModeMath.ease(p).toFloat()
        ModeMath.shape(from, t, warm, a, level)
        ModeMath.shape(to, t, warm, b, level)
        ModeMath.blend(a, b, p, mixed)
        val x = start.center.x + (goal.center.x - start.center.x) * e
        val y = start.center.y + (goal.center.y - start.center.y) * e
        val unit = startUnit + (goalUnit - startUnit) * e
        with(painter) { drawObject(mixed, t, warm, x, y, unit, 1f, pearl, glow) }
    }
}

/**
 * The three small shapes at the foot of every screen: Sukoon's dot, Kaam's five bars,
 * Market's crosshair. The one on screen is lit.
 */
@Composable
fun ModeSwitcher(current: IraMode, ink: Color, onPick: (IraMode) -> Unit, modifier: Modifier = Modifier) {
    Row(
        modifier.clip(RoundedCornerShape(22.dp)).background(ink.copy(alpha = 0.08f)).padding(4.dp),
        horizontalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        for (mode in IraMode.entries) {
            val on = mode == current
            Box(
                Modifier
                    .size(width = 46.dp, height = 34.dp)
                    .clip(RoundedCornerShape(17.dp))
                    .background(if (on) ink.copy(alpha = 0.15f) else Color.Transparent)
                    .clickable { onPick(mode) }
                    .semantics {
                        contentDescription = "${mode.label} mode, ${mode.note}"
                        role = Role.Tab
                        selected = on
                    },
                contentAlignment = Alignment.Center,
            ) {
                Glyph(mode, ink.copy(alpha = if (on) 1f else 0.34f), Modifier.size(20.dp))
            }
        }
    }
}

/** A mode's glyph, drawn as in the design's 16-unit icon. */
@Composable
fun Glyph(mode: IraMode, color: Color, modifier: Modifier = Modifier) {
    Canvas(modifier) {
        val u = size.minDimension / 16f
        when (mode) {
            IraMode.SUKOON -> drawCircle(color, radius = 5.4f * u, center = Offset(8 * u, 8 * u))
            IraMode.MARKET -> {
                drawCircle(color, radius = 4.6f * u, center = Offset(8 * u, 8 * u), style = Stroke(1.5f * u))
                val w = 1.2f * u
                drawLine(color, Offset(8 * u, 0.8f * u), Offset(8 * u, 2.4f * u), w, StrokeCap.Round)
                drawLine(color, Offset(8 * u, 13.6f * u), Offset(8 * u, 15.2f * u), w, StrokeCap.Round)
                drawLine(color, Offset(0.8f * u, 8 * u), Offset(2.4f * u, 8 * u), w, StrokeCap.Round)
                drawLine(color, Offset(13.6f * u, 8 * u), Offset(15.2f * u, 8 * u), w, StrokeCap.Round)
            }
            IraMode.KAAM -> {
                val w = 1.7f * u
                for (bar in KAAM_BARS) drawLine(color, Offset(bar[0] * u, bar[1] * u), Offset(bar[0] * u, bar[2] * u), w, StrokeCap.Round)
            }
        }
    }
}

/** Kaam's glyph: five bars, x and the two ends, in 16 units. */
private val KAAM_BARS = arrayOf(floatArrayOf(2.2f, 6.6f, 9.4f), floatArrayOf(5.1f, 4.8f, 11.2f), floatArrayOf(8f, 3f, 13f), floatArrayOf(10.9f, 4.8f, 11.2f), floatArrayOf(13.8f, 6.6f, 9.4f))

/** A colour part of the way from one mode's to another's. */
fun mixColor(a: Color, b: Color, t: Float): Color = lerp(a, b, t.coerceIn(0f, 1f))
