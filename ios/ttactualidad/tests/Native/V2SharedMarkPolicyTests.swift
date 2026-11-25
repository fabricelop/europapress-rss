import Foundation
import XCTest

final class V2SharedMarkPolicyTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1800000000)

    func testUnknownIsNotUnmarked() {
        let e = V2SharedMarkPolicy.Episode(id: "a", rank: 1, enteredAt: now.addingTimeInterval(-60))
        XCTAssertEqual(V2SharedMarkPolicy.state(for: e, snapshot: nil, now: now), .unknown)
        let old = V2SharedMarkPolicy.Snapshot(capturedAt: now.addingTimeInterval(-121), marks: [:], complete: true)
        XCTAssertEqual(V2SharedMarkPolicy.state(for: e, snapshot: old, now: now), .unknown)
    }

    func testPartialSnapshotAndMismatchedReceiptNeverConfirm() {
        let entered = now.addingTimeInterval(-60)
        let e = V2SharedMarkPolicy.Episode(id: "a", rank: 1, enteredAt: entered)
        let partial = V2SharedMarkPolicy.Snapshot(capturedAt: now, marks: [:], complete: false)
        XCTAssertEqual(V2SharedMarkPolicy.state(for: e, snapshot: partial, now: now), .unknown)
        let request = V2SharedMarkPolicy.Request(operationID: UUID(), trendID: "a", enteredAt: entered, marked: true)
        let other = V2SharedMarkPolicy.Request(operationID: UUID(), trendID: "a", enteredAt: entered, marked: true)
        let snapshot = V2SharedMarkPolicy.Snapshot(capturedAt: now, marks: ["a": now], complete: true)
        XCTAssertFalse(V2SharedMarkPolicy.confirms(.init(request: other, persisted: true, snapshot: snapshot), request: request, episode: e, now: now))
        XCTAssertFalse(V2SharedMarkPolicy.confirms(.init(request: request, persisted: false, snapshot: snapshot), request: request, episode: e, now: now))
        XCTAssertTrue(V2SharedMarkPolicy.confirms(.init(request: request, persisted: true, snapshot: snapshot), request: request, episode: e, now: now))
        let reentry = V2SharedMarkPolicy.Episode(id: "a", rank: 1, enteredAt: now)
        XCTAssertFalse(V2SharedMarkPolicy.confirms(.init(request: request, persisted: true, snapshot: snapshot), request: request, episode: reentry, now: now))
    }

    func testRExpiresOnNewTop30Episode() {
        let e = V2SharedMarkPolicy.Episode(id: "a", rank: 1, enteredAt: now.addingTimeInterval(-60))
        let earlier = V2SharedMarkPolicy.Snapshot(capturedAt: now, marks: ["a": now.addingTimeInterval(-61)], complete: true)
        XCTAssertEqual(V2SharedMarkPolicy.state(for: e, snapshot: earlier, now: now), .unmarked)
        let current = V2SharedMarkPolicy.Snapshot(capturedAt: now, marks: ["a": now.addingTimeInterval(-30)], complete: true)
        XCTAssertEqual(V2SharedMarkPolicy.state(for: e, snapshot: current, now: now), .marked)
    }

    func testCounterRequiresAllThirtyAndFreshSnapshot() {
        let rows = (1...30).map { V2SharedMarkPolicy.Episode(id: "id-\($0)", rank: $0, enteredAt: now.addingTimeInterval(-60)) }
        let snapshot = V2SharedMarkPolicy.Snapshot(capturedAt: now, marks: ["id-1": now], complete: true)
        XCTAssertNil(V2SharedMarkPolicy.remaining(rows, snapshot: nil, now: now))
        XCTAssertNil(V2SharedMarkPolicy.remaining(Array(rows.dropLast()), snapshot: snapshot, now: now))
        XCTAssertEqual(V2SharedMarkPolicy.remaining(rows, snapshot: snapshot, now: now), 29)
    }
}
