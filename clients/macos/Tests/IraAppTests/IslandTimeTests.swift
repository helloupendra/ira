import Foundation
import Testing
@testable import Ira

/// The urgent island's header: an alert left from an earlier day must never read as just now.
struct IslandTimeTests {
    private let calendar: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Asia/Kolkata")!
        return calendar
    }()

    private func ist(_ day: Int, _ hour: Int, _ minute: Int) -> Date {
        calendar.date(from: DateComponents(year: 2026, month: 12, day: day, hour: hour, minute: minute))!
    }

    @Test func todayShowsTheTimeAlone() {
        let text = SukoonIsland.when(ist(4, 9, 32), now: ist(4, 11, 0), calendar: calendar)
        #expect(!text.contains("Yesterday"))
        #expect(!text.contains("Dec"))
    }

    @Test func yesterdaySaysSo() {
        let text = SukoonIsland.when(ist(3, 9, 32), now: ist(4, 1, 47), calendar: calendar)
        #expect(text.hasPrefix("Yesterday "))
    }

    @Test func olderShowsTheDate() {
        let text = SukoonIsland.when(ist(1, 9, 32), now: ist(4, 1, 47), calendar: calendar)
        #expect(text.contains("Dec"))
        #expect(!text.hasPrefix("Yesterday"))
    }
}
