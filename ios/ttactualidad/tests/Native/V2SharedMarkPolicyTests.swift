import Foundation
import XCTest

final class V2SharedMarkPolicyTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1800000000)

    func testUnknownIsNotUnmarked() {
        let e = V2SharedMarkPolicy.Episode(id: "a", rank: 1, enteredAt: now.addingTimeInterval(-60))
        XCTAssertEqual(V2SharedMarkPolicy.state(for: e, snapshot: nil, now: now), .unknown)
        let old = V2SharedMarkPolicy.Snapshot(capturedAt: now.addingTimeInterval(-121), marks: [:])
        XCTAssertEqual(V2SharedMarkPolicy.state(for: e, snapshot: old, now: now), .unknown)
    }

    func testRExpiresOnNewTop30Episode() {
        let e = V2SharedMarkPolicy.Episode(id: "a", rank: 1, enteredAt: now.addingTimeInterval(-60))
        let earlier = V2SharedMarkPolicy.Snapshot(capturedAt: now, marks: ["a": now.addingTimeInterval(-61)])
        XCTAssertEqual(V2SharedMarkPolicy.state(for: e, snapshot: earlier, now: now), .unmarked)
        let current = V2SharedMarkPolicy.Snapshot(capturedAt: now, marks: ["a": now.addingTimeInterval(-30)])
        XCTAssertEqual(V2SharedMarkPolicy.state(for: e, snapshot: current, now: now), .marked)
    }

    func testCounterRequiresAllThirtyAndFreshSnapshot() {
        let rows = (1...30).map { V2SharedMarkPolicy.Episode(id: "id-\($0)", rank: $0, enteredAt: now.addingTimeInterval(-60)) }
        let snapshot = V2SharedMarkPolicy.Snapshot(capturedAt: now, marks: ["id-1": now])
        XCTAssertNil(V2SharedMarkPolicy.remaining(rows, snapshot: nil, now: now))
        XCTAssertNil(V2SharedMarkPolicy.remaining(Array(rows.dropLast()), snapshot: snapshot, now: now))
        XCTAssertEqual(V2SharedMarkPolicy.remaining(rows, snapshot: snapshot, now: now), 29)
    }
}
