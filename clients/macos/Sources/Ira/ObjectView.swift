import AppKit
import IraKit
import SwiftUI

/// Ira's object drawn: engine.js's `draw`, in a SwiftUI Canvas. The state comes from
/// `IraObject` (the shapes and the blend between them); this only paints it, in a 300-unit
/// square scaled to the view.
struct ObjectCanvas: View {
    let state: IraObject.State
    /// Milliseconds, for what turns on its own: the furniture's arcs, the pearl's colours,
    /// its breathing.
    let t: Double
    var warm = false

    var body: some View {
        Canvas { context, size in
            ObjectCanvas.draw(state, t: t, warm: warm, in: &context, size: size)
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    static func color(_ c: IraObject.RGB, _ alpha: Double = 1) -> Color {
        Color(.sRGB, red: c.r / 255, green: c.g / 255, blue: c.b / 255, opacity: alpha)
    }

    /// An arc as a polyline, angles in radians, clockwise on screen as canvas's `arc` draws.
    private static func arc(_ path: inout Path, radius: Double, from: Double, to: Double, center: CGPoint = .zero) {
        let steps = max(2, Int(abs(to - from) / 0.04))
        for step in 0...steps {
            let a = from + (to - from) * Double(step) / Double(steps)
            let point = CGPoint(x: center.x + radius * cos(a), y: center.y + radius * sin(a))
            step == 0 ? path.move(to: point) : path.addLine(to: point)
        }
    }

    static func draw(_ s: IraObject.State, t: Double, warm: Bool, in context: inout GraphicsContext, size: CGSize) {
        let side = min(size.width, size.height)
        let k = side / 300
        var ctx = context
        ctx.translateBy(x: (size.width - side) / 2, y: (size.height - side) / 2)
        ctx.scaleBy(x: k, y: k)
        let tau = Double.pi * 2
        let round = { (width: Double) in StrokeStyle(lineWidth: width, lineCap: .round) }

        // Market's furniture: ticks, a thin ring and two slow arcs.
        let f = s.furniture
        if f > 0.01 {
            var g = ctx
            g.translateBy(x: 150, y: 150)
            let scale = IraObject.lerp(0.88, 1, f)
            g.scaleBy(x: scale, y: scale)
            let cyan = color(IraObject.cyan)
            var ticks = Path()
            for i in 0..<72 {
                let a = Double(i) / 72 * tau
                let r0 = i % 6 != 0 ? 134 : 130.5, r1 = i % 6 != 0 ? 138.0 : 141.0
                ticks.move(to: CGPoint(x: r0 * cos(a), y: r0 * sin(a)))
                ticks.addLine(to: CGPoint(x: r1 * cos(a), y: r1 * sin(a)))
            }
            g.stroke(ticks, with: .color(cyan.opacity(0.32 * f)), style: round(1))
            var ring = Path()
            arc(&ring, radius: 124, from: 0, to: tau)
            g.stroke(ring, with: .color(cyan.opacity(0.26 * f)), style: round(0.8))
            var turn = t / 26000 * tau
            var slow = Path()
            arc(&slow, radius: 127, from: turn, to: turn + 0.9)
            arc(&slow, radius: 127, from: turn + 2.1, to: turn + 2.45)
            g.stroke(slow, with: .color(cyan.opacity(0.95 * f)), style: round(2.4))
            turn = -t / 38000 * tau
            var slower = Path()
            arc(&slower, radius: 116, from: turn, to: turn + 0.52)
            arc(&slower, radius: 116, from: turn + 3.1, to: turn + 4.15)
            g.stroke(slower, with: .color(cyan.opacity(0.5 * f)), style: round(1.3))
        }

        // The disc: a pearl when whole, a ring when its centre is cleared.
        let r = IraObject.breathing(s.disc.radius, t: t)
        let hole = s.disc.hole, pearl = s.disc.pearl, glow = s.disc.glow, alpha = s.disc.alpha
        let centre = CGPoint(x: 150, y: 150)
        if alpha > 0.01 {
            var body = Path(ellipseIn: CGRect(x: 150 - r, y: 150 - r, width: 2 * r, height: 2 * r))
            if hole > 0.002 {
                let inner = r * hole
                body.addEllipse(in: CGRect(x: 150 - inner, y: 150 - inner, width: 2 * inner, height: 2 * inner))
            }
            let evenOdd = FillStyle(eoFill: true)
            if pearl > 0.01 {
                let cast: IraObject.RGB = warm ? IraObject.RGB(255, 120, 100) : IraObject.RGB(180, 150, 255)
                ctx.fill(
                    Path(CGRect(x: 0, y: 0, width: 300, height: 300)),
                    with: .radialGradient(
                        Gradient(colors: [color(cast, 0.3 * pearl * alpha), color(cast, 0)]),
                        center: CGPoint(x: 150, y: 150 + r * 0.3), startRadius: r * 0.2, endRadius: r * 1.5))
                var p = ctx
                p.opacity = alpha * pearl
                p.addFilter(.blur(radius: 5))
                p.addFilter(.saturation(1.15))
                let colours = warm ? IraObject.warm : IraObject.pearl
                var stops = colours.enumerated().map { Gradient.Stop(color: color($0.element), location: Double($0.offset) / Double(colours.count)) }
                stops.append(Gradient.Stop(color: color(colours[0]), location: 1))
                p.fill(body, with: .conicGradient(Gradient(stops: stops), center: centre, angle: .radians(t / 14000 * tau - 2.6)), style: evenOdd)
                p.fill(
                    body,
                    with: .radialGradient(
                        Gradient(stops: [.init(color: .white.opacity(0.95), location: 0), .init(color: .white.opacity(0), location: 0.45)]),
                        center: CGPoint(x: 150 - r * 0.34, y: 150 - r * 0.42), startRadius: 0, endRadius: r * 0.85),
                    style: evenOdd)
            }
            if glow > 0.01 {
                ctx.fill(
                    Path(ellipseIn: CGRect(x: 150 - r * 1.35, y: 150 - r * 1.35, width: r * 2.7, height: r * 2.7)),
                    with: .radialGradient(
                        Gradient(stops: [
                            .init(color: color(IraObject.RGB(143, 239, 255), 0.4 * glow * alpha), location: 0),
                            .init(color: color(IraObject.RGB(63, 169, 255), 0.1 * glow * alpha), location: 0.6),
                            .init(color: color(IraObject.RGB(63, 169, 255), 0), location: 1),
                        ]),
                        center: centre, startRadius: 0, endRadius: r * 1.35))
                var g = ctx
                g.opacity = alpha * glow
                g.addFilter(.shadow(color: color(IraObject.cyan, 0.9), radius: 6))
                g.fill(body, with: .color(color(IraObject.cyan)), style: evenOdd)
            }
        }

        for stroke in s.strokes where stroke.alpha >= 0.01 {
            var line = Path()
            line.move(to: CGPoint(x: stroke.x1, y: stroke.y1))
            line.addLine(to: CGPoint(x: stroke.x2, y: stroke.y2))
            ctx.stroke(line, with: .color(color(stroke.colour, stroke.alpha)), style: round(stroke.width))
        }
    }
}

/// The time the object keeps, in milliseconds since Ira started: the same clock for every
/// look, so a change picks the object up where it was.
enum ObjectClock {
    static let zero = Date()
    static func ms(_ date: Date = Date()) -> Double { date.timeIntervalSince(zero) * 1000 }
}

/// The object at rest in one look: it breathes, its bars wobble and its arcs turn, about 30
/// times a second, and not at all while nothing shows it or less motion is asked for (then
/// it is drawn once, still, as the design's own engine does).
struct LiveObject: View {
    let mode: IraMode
    var warm = false
    /// Kaam's bars as a level meter: the voice's level, 0 to 1, while Ira hears or speaks.
    var energy: Double?
    /// Whether to keep drawing: the look is on screen.
    var running: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30, paused: !running || reduceMotion)) { timeline in
            let t = ObjectClock.ms(timeline.date)
            ObjectCanvas(
                state: IraObject.shape(mode, t: t, palette: warm ? IraObject.warm : IraObject.pearl, energy: energy),
                t: t, warm: warm)
        }
    }
}

/// The three small shapes: the dot (Sukoon), the five bars (Kaam), the crosshair (Market),
/// drawn from the design's 16-unit glyphs.
struct ModeGlyph: View {
    let mode: IraMode
    var size: CGFloat = 15

    var body: some View {
        Canvas { context, canvas in
            let k = min(canvas.width, canvas.height) / 16
            context.scaleBy(x: k, y: k)
            let ink = GraphicsContext.Shading.foreground
            switch mode {
            case .sukoon:
                context.fill(Path(ellipseIn: CGRect(x: 8 - 5.4, y: 8 - 5.4, width: 10.8, height: 10.8)), with: ink)
            case .market:
                context.stroke(Path(ellipseIn: CGRect(x: 8 - 4.6, y: 8 - 4.6, width: 9.2, height: 9.2)), with: ink, lineWidth: 1.5)
                var ticks = Path()
                for (a, b) in [((8.0, 0.8), (8.0, 2.4)), ((8, 13.6), (8, 15.2)), ((0.8, 8), (2.4, 8)), ((13.6, 8), (15.2, 8))] {
                    ticks.move(to: CGPoint(x: a.0, y: a.1))
                    ticks.addLine(to: CGPoint(x: b.0, y: b.1))
                }
                context.stroke(ticks, with: ink, style: StrokeStyle(lineWidth: 1.2, lineCap: .round))
            case .kaam:
                var bars = Path()
                for (x, top, bottom) in [(2.2, 6.6, 9.4), (5.1, 4.8, 11.2), (8, 3, 13), (10.9, 4.8, 11.2), (13.8, 6.6, 9.4)] {
                    bars.move(to: CGPoint(x: x, y: top))
                    bars.addLine(to: CGPoint(x: x, y: bottom))
                }
                context.stroke(bars, with: ink, style: StrokeStyle(lineWidth: 1.7, lineCap: .round))
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// The switcher in a look: the three shapes in a pill, the one on screen raised.
struct ModeSwitcher: View {
    let current: IraMode
    let choose: (IraMode) -> Void
    /// The look's own colours: the shapes, the pill, the raised one.
    var ink: Color
    var faint: Color
    var pill: Color
    var raised: Color
    var size: CGFloat = 26

    var body: some View {
        HStack(spacing: 2) {
            ForEach(IraMode.allCases, id: \.self) { mode in
                Button {
                    choose(mode)
                } label: {
                    ModeGlyph(mode: mode, size: size * 0.5)
                        .foregroundStyle(mode == current ? ink : faint)
                        .frame(width: size * 1.35, height: size)
                        .background(Capsule().fill(mode == current ? raised : .clear))
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .help("\(mode.label) · \(mode.mood)  (\(ModeKeys.describe(mode)))")
                .accessibilityLabel("\(mode.label) mode")
                .accessibilityAddTraits(mode == current ? .isSelected : [])
            }
        }
        .padding(3)
        .background(Capsule().fill(pill))
    }
}

/// The modes' keys, everywhere on the Mac: ⌃⌥⌘1 Sukoon, ⌃⌥⌘2 Kaam, ⌃⌥⌘3 Market (the same
/// modifiers as Drop's ⌃⌥⌘V and ⌃⌥⌘C).
enum ModeKeys {
    static func key(_ mode: IraMode) -> String {
        switch mode {
        case .sukoon: return "1"
        case .kaam: return "2"
        case .market: return "3"
        }
    }

    static func describe(_ mode: IraMode) -> String { "⌃⌥⌘" + key(mode) }
}
