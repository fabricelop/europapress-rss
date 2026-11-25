import Foundation
import XCTest
@testable import TTActualidad

@MainActor
final class V2OriginalSessionTests: XCTestCase {
    func testOfficialLoginRankingAndMarkReadback() async throws {
        let now = Date()
        let fmt = ISO8601DateFormatter()
        fmt.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let entered = fmt.string(from: now.addingTimeInterval(-180))
        let captured = fmt.string(from: now.addingTimeInterval(-60))
        let id = "trv2-" + String(format: "%024x", 1)
        let rows: [[String: Any]] = (1...30).map { rank in
            ["trend_id": "trv2-" + String(format: "%024x", rank), "rank": rank,
             "revision": 1, "name": "Trend \(rank)", "entered_top30_at": entered]
        }
        let token = "v1.\(Int64(now.addingTimeInterval(3600).timeIntervalSince1970 * 1000))." +
            String(repeating: "a", count: 22) + "." + String(repeating: "b", count: 43)
        var marked = false
        var requests: [String] = []
        let client = V2OriginalSession { request in
            let path = request.url!.path
            requests.append(path)
            XCTAssertEqual(request.url?.host, "ttactualidad-v2-private-test.fabricelop.workers.dev")
            var headers = ["Content-Type": "application/json"]
            var value: [String: Any]
            if path == "/api/login" {
                XCTAssertNil(request.value(forHTTPHeaderField: "Cookie"))
                XCTAssertEqual(request.value(forHTTPHeaderField: "Origin"), V2OriginalSession.origin)
                headers["Set-Cookie"] = "__Host-ttv2=\(token); Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=3600"
                value = ["ok": true]
            } else {
                XCTAssertEqual(request.value(forHTTPHeaderField: "Cookie"), "__Host-ttv2=" + token)
                if path == "/api/me" { value = ["authenticated": true] }
                else if path == "/api/state/web-top30.json" {
                    value = ["project": "ttactualidad-v2", "country": "ES", "count": 30,
                             "captured_at": captured, "items": rows]
                } else if path == "/api/marks" && request.httpMethod == "POST" {
                    let body = try XCTUnwrap(JSONSerialization.jsonObject(with: request.httpBody!) as? [String: Any])
                    XCTAssertEqual(body["entered_top30_at"] as? String, entered)
                    XCTAssertEqual(body["trend_id"] as? String, id)
                    marked = true
                    value = ["ok": true, "trend_id": id, "marked": true, "marked_at": fmt.string(from: now)]
                } else if path == "/api/marks" {
                    let marks: [String: String] = marked ? [id: fmt.string(from: now)] : [:]
                    value = ["marks": marks, "captured_at": fmt.string(from: now)]
                } else if path == "/api/publication-count" {
                    value = ["count": 1, "window_hours": 24, "events": [["event_id": "fake"]]]
                } else { value = ["ok": true] }
            }
            return (try JSONSerialization.data(withJSONObject: value),
                    HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: headers)!)
        }
        await client.login(String(repeating: "p", count: 20))
        XCTAssertTrue(client.authenticated)
        _ = try await client.ranking()
        let snapshot = try await client.read()
        XCTAssertTrue(snapshot.complete)
        XCTAssertTrue(snapshot.marks.isEmpty)
        let request = V2SharedMarkPolicy.Request(operationID: UUID(), trendID: id,
            enteredAt: try XCTUnwrap(V2TrendFeed.date(entered)), marked: true)
        let receipt = try await client.set(request)
        XCTAssertTrue(receipt.persisted)
        XCTAssertNotNil(receipt.snapshot.marks[id])
        await client.refreshPublicationCount()
        XCTAssertEqual(client.publicationCount, 1)
        await client.logout()
        XCTAssertFalse(client.authenticated)
        XCTAssertNil(client.publicationCount)
        XCTAssertEqual(requests, ["/api/login", "/api/me", "/api/state/web-top30.json",
                                  "/api/marks", "/api/marks", "/api/marks",
                                  "/api/publication-count", "/api/logout"])
    }

    func testRejectsRedirectAndDoesNotSendPasswordToOtherOrigin() async {
        var calls = 0
        let client = V2OriginalSession { _ in
            calls += 1
            return (Data("{}".utf8), HTTPURLResponse(url: URL(string: "https://example.invalid")!,
                    statusCode: 200, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!)
        }
        await client.login(String(repeating: "p", count: 20))
        XCTAssertFalse(client.authenticated)
        XCTAssertEqual(calls, 1)
    }
}
