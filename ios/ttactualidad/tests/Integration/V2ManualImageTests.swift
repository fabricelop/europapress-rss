import Foundation
import XCTest
@testable import TTActualidad

@MainActor
final class V2ManualImageTests: XCTestCase {
    private let id = "trv2-000000000000000000000001"
    // Artificial bytes for protocol-only tests, not an actual display raster.
    private var bytes: Data {
        Data([137,80,78,71,13,10,26,10] + Array(repeating: UInt8(7), count: 10_000))
    }

    private func record(_ hash: String, url: String? = nil) -> [String: Any] {
        let expected = V2ManualImageRecord.site + "/images/v2-manual/" + id + "-r1-" + String(hash.prefix(12)) + ".png"
        return ["trend_id": id, "revision": 1, "sha256": hash,
                "mime": "image/png", "image_url": url ?? expected]
    }

    func testCatalogRejectsWrongOriginAndDuplicateRevision() throws {
        let hash = V2ManualImageRecord.digest(bytes)
        let valid = record(hash)
        let data = try JSONSerialization.data(withJSONObject: ["schema_version": 1, "images": [valid]])
        let entries = try V2ManualImageRecord.catalog(data)
        XCTAssertEqual(entries.count, 1)
        XCTAssertEqual(entries[id + ":1"]?.sha256, hash)
        for rows in [[valid, valid], [record(hash, url: "https://example.invalid/image.png")]] {
            let invalid = try JSONSerialization.data(withJSONObject: ["schema_version": 1, "images": rows])
            XCTAssertThrowsError(try V2ManualImageRecord.catalog(invalid))
        }
        XCTAssertNil(V2ManualImageRecord.format(Data([137,80,78,71,13,10,26,10])))
        XCTAssertEqual(V2ManualImageRecord.format(bytes), "image/png")
        XCTAssertNil(V2ManualImageRecord.format(Data(repeating: 7, count: 10_008)))
    }

    func testManualImageDoesNotReappearWhenSuppressedOrFlagsUnknown() throws {
        let hash = V2ManualImageRecord.digest(bytes)
        let catalog = try V2ManualImageRecord.catalog(JSONSerialization.data(withJSONObject: [
            "schema_version": 1, "images": [record(hash)]
        ]))
        var row: [String: Any] = ["trend_id": id, "rank": 1, "revision": 1, "name": "Test",
            "status": "explicada", "image_available": false, "public_image_visible": false,
            "image_suppressed": false, "re_in_progress": false]
        func decode(_ row: [String: Any]) throws -> V2TrendRecord {
            let raw = try JSONSerialization.data(withJSONObject: ["items": [row]])
            return try XCTUnwrap(V2TrendFeed.decode(raw, images: [:], manual: catalog).0.first)
        }
        XCTAssertTrue(try decode(row).imageAvailable)
        row["image_suppressed"] = true
        XCTAssertFalse(try decode(row).imageAvailable)
        XCTAssertNil(try decode(row).manualImage)
        row["image_suppressed"] = false
        row.removeValue(forKey: "public_image_visible")
        XCTAssertFalse(try decode(row).imageAvailable)
        row["public_image_visible"] = false
        row["re_in_progress"] = true
        XCTAssertFalse(try decode(row).imageAvailable)
        row["re_in_progress"] = false
        row["revision"] = 2
        XCTAssertFalse(try decode(row).imageAvailable)
    }

    func testOneUseTicketAndReadbackWithoutCookieOnSite() async throws {
        let now = Date()
        let fmt = ISO8601DateFormatter()
        fmt.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let entered = fmt.string(from: now.addingTimeInterval(-180))
        let captured = fmt.string(from: now.addingTimeInterval(-60))
        let token = "v1.\(Int64(now.addingTimeInterval(3600).timeIntervalSince1970 * 1000))." +
            String(repeating: "a", count: 22) + "." + String(repeating: "b", count: 43)
        let ticket = String(repeating: "c", count: 43)
        let raster = bytes
        let hash = V2ManualImageRecord.digest(raster)
        let saved = record(hash)
        var uploaded = false
        var visibilityOff = false
        var postCount = 0
        var ticketCount = 0
        var reads = 0
        let rows: [[String: Any]] = (1...30).map { rank in
            ["trend_id": "trv2-" + String(format: "%024x", rank), "rank": rank,
             "revision": 1, "name": "Trend \(rank)", "entered_top30_at": entered,
             "status": "explicada", "image_available": false, "image_in_progress": false,
             "public_image_visible": false, "image_suppressed": false, "re_in_progress": false]
        }
        let client = V2OriginalSession { request in
            let url = try XCTUnwrap(request.url)
            let path = url.path
            var headers = ["Content-Type": "application/json"]
            var value: [String: Any]
            if url.host == "ttactualidad.rainyraven22.chatgpt.site" {
                XCTAssertNil(request.value(forHTTPHeaderField: "Cookie"))
                XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
                if path == "/api/manual-v2-image/catalog" {
                    value = ["schema_version": 1, "images": uploaded ? [saved] : []]
                } else if path == "/api/manual-v2-image" {
                    XCTAssertTrue(visibilityOff)
                    XCTAssertEqual(request.httpMethod, "POST")
                    let body = try XCTUnwrap(request.httpBody)
                    XCTAssertNotNil(body.range(of: raster))
                    XCTAssertNotNil(body.range(of: Data(ticket.utf8)))
                    XCTAssertNil(body.range(of: Data(token.utf8)))
                    postCount += 1
                    uploaded = true
                    value = ["image": saved]
                } else {
                    XCTAssertEqual(url.absoluteString, saved["image_url"] as? String)
                    reads += 1
                    return (raster, HTTPURLResponse(url: url, statusCode: 200, httpVersion: nil,
                                  headerFields: ["Content-Type": "image/png"])!)
                }
            } else {
                XCTAssertEqual(url.host, "ttactualidad-v2-private-test.fabricelop.workers.dev")
                if path == "/api/login" {
                    headers["Set-Cookie"] = "__Host-ttv2=\(token); Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=3600"
                    value = ["ok": true]
                } else {
                    XCTAssertEqual(request.value(forHTTPHeaderField: "Cookie"), "__Host-ttv2=" + token)
                    switch path {
                    case "/api/me": value = ["authenticated": true]
                    case "/api/state/web-top30.json":
                        value = ["project": "ttactualidad-v2", "country": "ES", "count": 30,
                                 "captured_at": captured, "items": rows]
                    case "/api/manual-image-ticket":
                        ticketCount += 1
                        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(request.httpBody)) as? [String: Any])
                        XCTAssertEqual(body["sha256"] as? String, hash)
                        XCTAssertEqual(body["bytes"] as? Int, raster.count)
                        value = ["ok": true, "trend_id": self.id, "revision": 1,
                                 "ticket": ticket, "expires_at_ms": now.addingTimeInterval(300).timeIntervalSince1970 * 1000]
                    case "/api/image-visibility":
                        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(request.httpBody)) as? [String: Any])
                        XCTAssertEqual(body["visible"] as? Bool, false)
                        XCTAssertEqual(body["scope"] as? String, "public")
                        visibilityOff = true
                        value = ["ok": true, "trend_id": self.id, "revision": 1,
                                 "scope": "public", "visible": false]
                    default: XCTFail("Unexpected path \(path)"); value = ["ok": false]
                    }
                }
            }
            return (try JSONSerialization.data(withJSONObject: value),
                    HTTPURLResponse(url: url, statusCode: 200, httpVersion: nil, headerFields: headers)!)
        }
        await client.login(String(repeating: "p", count: 20))
        let ranking = try await client.ranking()
        let manual = await client.refreshManualCatalog()
        let item = try XCTUnwrap(V2TrendFeed.decode(ranking, images: [:], manual: manual).0.first)
        XCTAssertTrue(client.canSaveManualImage(item))
        try await client.saveManualImage(item, data: raster)
        XCTAssertEqual(ticketCount, 1)
        XCTAssertEqual(postCount, 1)
        XCTAssertEqual(reads, 1)
        XCTAssertFalse(client.canSaveManualImage(item))
        do {
            try await client.saveManualImage(item, data: raster)
            XCTFail("Must not submit a second image for the same revision")
        } catch {}
        XCTAssertEqual(postCount, 1)
        XCTAssertEqual(ticketCount, 1)
    }
}
