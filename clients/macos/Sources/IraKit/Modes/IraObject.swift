import Foundation

/// Ira's object and the change between its three shapes: a port of the approved design's
/// engine.js (the design round of 29 Nov 2026), number for number.
///
/// One object: sixty short strokes and one disc.
/// * Sukoon: the disc is a soft pearl; the strokes rest, unseen, on its edge.
/// * Market: the disc's centre clears and its edge is the ring; the strokes stand round it
///   as level bars, with the ring's furniture (ticks, a thin ring, two slow arcs).
/// * Kaam: the disc lets go; the strokes are combed straight into five bars.
///
/// Everything here is a function of (from, to, milliseconds), in a 300-unit square, so a
/// change can be played, replayed or stepped a frame at a time for a picture. Drawing it
/// is the app's (ObjectCanvas).
public enum IraObject {
    public static let strokes = 60

    /// A colour, 0 to 255 a channel, as engine.js keeps them.
    public struct RGB: Equatable, Sendable {
        public var r: Double
        public var g: Double
        public var b: Double

        public init(_ r: Double, _ g: Double, _ b: Double) {
            self.r = r
            self.g = g
            self.b = b
        }

        public func mixed(with other: RGB, _ t: Double) -> RGB {
            RGB(lerp(r, other.r, t), lerp(g, other.g, t), lerp(b, other.b, t))
        }
    }

    public static let pearl = [RGB(255, 177, 153), RGB(201, 167, 255), RGB(127, 216, 208), RGB(255, 217, 168)]
    /// The pearl during an urgent alert.
    public static let warm = [RGB(255, 122, 104), RGB(255, 176, 120), RGB(255, 96, 128), RGB(255, 205, 160)]
    public static let cyan = RGB(110, 231, 255)
    public static let green = RGB(126, 231, 135)
    static let bars: [Double] = [0.42, 0.72, 1, 0.72, 0.42]

    /// How much of the 300-unit drawing each shape fills, so a dock can say how big the object is.
    public static func extent(_ mode: IraMode) -> Double {
        switch mode {
        case .sukoon: return 140
        case .market: return 284
        case .kaam: return 156
        }
    }

    /// The size of the drawing (its 300-unit square, in points) that makes `mode`'s shape
    /// `width` points across.
    public static func canvas(for mode: IraMode, width: Double) -> Double {
        width * 300 / extent(mode)
    }

    /// One stroke: a line from (x1, y1) to (x2, y2).
    public struct Stroke: Equatable, Sendable {
        public var x1, y1, x2, y2, width: Double
        public var colour: RGB
        public var alpha: Double
    }

    /// The disc: its radius, how much of its centre is cleared (0 to 1), how much of it is
    /// pearl, how much glows, and how much shows at all.
    public struct Disc: Equatable, Sendable {
        public var radius, hole, pearl, glow, alpha: Double

        init(_ radius: Double, _ hole: Double, _ pearl: Double, _ glow: Double, _ alpha: Double) {
            self.radius = radius
            self.hole = hole
            self.pearl = pearl
            self.glow = glow
            self.alpha = alpha
        }
    }

    /// The object at one moment.
    public struct State: Equatable, Sendable {
        public var strokes: [Stroke]
        public var disc: Disc
        /// Market's ticks, thin ring and slow arcs: 0 (none) to 1.
        public var furniture: Double
    }

    // MARK: The maths of engine.js

    public static func clamp(_ x: Double) -> Double { x < 0 ? 0 : x > 1 ? 1 : x }
    public static func lerp(_ a: Double, _ b: Double, _ t: Double) -> Double { a + (b - a) * t }
    /// Ease in and out, cubic.
    public static func ease(_ t: Double) -> Double { t < 0.5 ? 4 * t * t * t : 1 - pow(-2 * t + 2, 3) / 2 }
    public static func wobble(_ i: Int, _ t: Double) -> Double {
        0.5 + 0.5 * sin(t / 230 + Double(i) * 1.7) * sin(t / 410 + Double(i) * 0.63)
    }

    static func around(_ palette: [RGB], _ f: Double) -> RGB {
        let x = f * Double(palette.count)
        let i = Int(floor(x)) % palette.count
        return palette[i].mixed(with: palette[(i + 1) % palette.count], x - floor(x))
    }

    static func angle(_ i: Int) -> Double { Double(i) / Double(strokes) * 2 * .pi - .pi / 2 }

    /// Strokes ranked left to right, so the ring combs sideways into the five bars.
    public static let rank: [Int] = {
        let order = (0..<strokes).sorted { a, b in
            let ca = cos(angle(a)), cb = cos(angle(b))
            if ca != cb { return ca < cb }
            let sa = sin(angle(a)), sb = sin(angle(b))
            if sa != sb { return sa < sb }
            return a < b
        }
        var out = [Int](repeating: 0, count: strokes)
        for (place, stroke) in order.enumerated() { out[stroke] = place }
        return out
    }()

    /// The object in one mode at `t` milliseconds. `energy` (0 to 1), when given, is a voice
    /// level: Kaam's bars stand taller with it, as the level meter they are in Kaam.
    public static func shape(_ mode: IraMode, t: Double, palette: [RGB] = pearl, energy: Double? = nil) -> State {
        var list: [Stroke] = []
        list.reserveCapacity(strokes)
        for i in 0..<strokes {
            let a = angle(i), ca = cos(a), sa = sin(a)
            switch mode {
            case .market:
                let outer = 92 + 16 * wobble(i, t)
                list.append(Stroke(x1: 150 + 84 * ca, y1: 150 + 84 * sa, x2: 150 + outer * ca, y2: 150 + outer * sa, width: 2.4, colour: cyan, alpha: 0.95))
            case .kaam:
                let bar = rank[i] / 12
                let w = wobble(bar * 5 + 1, t)
                let lift = energy.map { 0.5 + 0.5 * clamp($0) * (0.55 + 0.45 * w) } ?? 0.72 + 0.28 * w
                let height = 150 * bars[bar] * lift
                let x = 150 + Double(bar - 2) * 32 + (Double(rank[i] % 12) - 5.5) * 1.9
                list.append(Stroke(x1: x, y1: 150 - height / 2, x2: x, y2: 150 + height / 2, width: 2.3, colour: green, alpha: 1))
            case .sukoon:
                list.append(Stroke(x1: 150 + 67 * ca, y1: 150 + 67 * sa, x2: 150 + 67 * ca, y2: 150 + 67 * sa, width: 2.4, colour: around(palette, Double(i) / Double(strokes)), alpha: 0))
            }
        }
        let disc: Disc
        switch mode {
        case .sukoon: disc = Disc(70, 0, 1, 0, 1)
        case .market: disc = Disc(70, 0.955, 0, 1, 1)
        case .kaam: disc = Disc(60, 0.9, 0, 0, 0)
        }
        return State(strokes: list, disc: disc, furniture: mode == .market ? 1 : 0)
    }

    /// Part of the way from one shape to another. The strokes go in a wave, left to right.
    public static func blend(_ a: State, _ b: State, _ p: Double) -> State {
        if p <= 0 { return a }
        if p >= 1 { return b }
        let e = ease(p)
        var list: [Stroke] = []
        list.reserveCapacity(strokes)
        for i in 0..<strokes {
            let q = ease(clamp(p * 1.4 - 0.4 * Double(rank[i]) / Double(strokes)))
            let s = a.strokes[i], t = b.strokes[i]
            list.append(Stroke(
                x1: lerp(s.x1, t.x1, q), y1: lerp(s.y1, t.y1, q), x2: lerp(s.x2, t.x2, q), y2: lerp(s.y2, t.y2, q),
                width: lerp(s.width, t.width, q), colour: s.colour.mixed(with: t.colour, q), alpha: lerp(s.alpha, t.alpha, q)))
        }
        // The disc. While it is thick it keeps the pearl's colours; it takes the ring's colour
        // only once it is thin. It appears in the first half of a change and goes in the second,
        // and a side that is not there borrows the other side's colours, so nothing changes
        // colour while it fades.
        let da = a.disc, db = b.disc
        let opening = db.hole >= da.hole, appearing = db.alpha >= da.alpha
        let hole = ease(clamp(opening ? p / 0.7 : (p - 0.3) / 0.7))
        let colour = ease(clamp(opening ? (p - 0.3) / 0.6 : p / 0.6))
        let seen = ease(clamp(appearing ? p / 0.5 : (p - 0.5) / 0.5))
        let pearlA = da.alpha == 0 ? db.pearl : da.pearl, glowA = da.alpha == 0 ? db.glow : da.glow
        let pearlB = db.alpha == 0 ? da.pearl : db.pearl, glowB = db.alpha == 0 ? da.glow : db.glow
        let disc = Disc(
            lerp(da.radius, db.radius, e), lerp(da.hole, db.hole, hole), lerp(pearlA, pearlB, colour),
            lerp(glowA, glowB, colour), lerp(da.alpha, db.alpha, seen))
        return State(strokes: list, disc: disc, furniture: lerp(a.furniture, b.furniture, e))
    }

    /// The disc's radius at `t`: it breathes, 1.2 % either way.
    public static func breathing(_ radius: Double, t: Double) -> Double { radius * (1 + 0.012 * sin(t / 900)) }
}

/// When each part of a change moves (the approved design's timings, rule 2 of the contract):
/// 900 ms in all; the object changes shape and place in 760 ms; the new background spreads
/// from it in 700 ms; old content leaves in 180 ms; new blocks rise from 280 ms, 50 ms apart,
/// 320 ms each. With less motion asked for, a 220 ms cross-fade and no travel.
public enum ModeSwitch {
    public static let total: Double = 900
    public static let object: Double = 760
    public static let background: Double = 700
    public static let leave: Double = 180
    public static let arriveFrom: Double = 280
    public static let arriveStep: Double = 50
    public static let arrive: Double = 320
    public static let reduced: Double = 220

    public static func duration(reduced less: Bool) -> Double { less ? reduced : total }

    /// How far the object has changed shape, 0 to 1 (blend's `p`).
    public static func shape(_ ms: Double) -> Double { IraObject.clamp(ms / object) }

    /// How far the object has travelled to its new place, 0 to 1.
    public static func travel(_ ms: Double) -> Double { IraObject.ease(shape(ms)) }

    /// How far the new background has spread, 0 to 1.
    public static func spread(_ ms: Double) -> Double { IraObject.ease(IraObject.clamp(ms / background)) }

    /// An old block: how much of it is left (opacity) and how far it has risen away (points).
    public static func leaving(_ ms: Double) -> (opacity: Double, offset: Double) {
        let q = 1 - IraObject.clamp(ms / leave)
        return (q, -6 * (1 - q))
    }

    /// A new block, the `index`th of its look: how much of it is there and how far below its
    /// place it still is (points).
    public static func arriving(_ index: Int, _ ms: Double) -> (opacity: Double, offset: Double) {
        let q = IraObject.ease(IraObject.clamp((ms - arriveFrom - arriveStep * Double(index)) / arrive))
        return (q, 12 * (1 - q))
    }

    /// The cross-fade: how much of the new look shows, 0 to 1.
    public static func fade(_ ms: Double) -> Double { IraObject.clamp(ms / reduced) }

    /// The cross-fade's object: the old shape fades out in the first half, the new one fades
    /// in in the second. Which shape, and how much of it.
    public static func fadedObject(_ ms: Double, from: IraMode, to: IraMode) -> (mode: IraMode, opacity: Double) {
        let half = reduced / 2
        return ms < half ? (from, 1 - ms / half) : (to, IraObject.clamp((ms - half) / half))
    }
}
