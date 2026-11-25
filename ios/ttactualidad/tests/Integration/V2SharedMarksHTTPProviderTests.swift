import Foundation
import XCTest
@testable import TTActualidad

@MainActor
final class V2SharedMarksHTTPProviderTests: XCTestCase {
    private let origin = URL(string: "https://example.invalid")!
    private let id = "trv2-6649ff5be4cf978f9506f316"
    private let stamp = "2026-11-25T20:00:00.000Z"
    private let schema = "TT_V2_NATIVE_MARKS_V1"

    private func response(_ request: URLRequest, _ object: [String: Any],
                          status: Int = 200, url: URL? = nil) throws -> (Data, URLResponse) {
        let data = try JSONSerialization.data(withJSONObject: object)
        return (data, HTTPURLResponse(url: url ?? request.url!, statusCode: status,
                                     httpVersion: "HTTP/1.1",
                                     headerFields: ["Content-Type": "application/json"])!)
    }

    private func wire(complete: Bool = true) -> [String: Any] {
        ["schema": schema, "complete": complete, "captured_at": stamp, "marks": [id: stamp]]
    }

    func testReadRequiresAuthenticatedCompleteResponse() async throws {
        let provider = try V2SharedMarksHTTPProvider(approvedOrigin: origin, credential: { String(repeating: "a", count: 32) },
            transport: { req in
                XCTAssertEqual(req.httpMethod, "GET")
                XCTAssertEqual(req.url?.path, "/api/native/v1/marks")
                XCTAssertEqual(req.value(forHTTPHeaderField: "Authorization"), "Bearer " + String(repeating: "a", count: 32))
                return try self.response(req, self.wire())
            })
        let snapshot = try await provider.read()
        XCTAssertTrue(snapshot.complete)
        XCTAssertEqual(snapshot.marks[id], V2TrendFeed.date(stamp))
    }

    func testPartialAndRedirectedResponseFailClosed() async throws {
        let partial = try V2SharedMarksHTTPProvider(approvedOrigin: origin, credential: { String(repeating: "b", count: 32) },
            transport: { req in try self.response(req, self.wire(complete: false)) })
        do { _ = try await partial.read(); XCTFail("Incomplete snapshot accepted") } catch {}
        let redirected = try V2SharedMarksHTTPProvider(approvedOrigin: origin, credential: { String(repeating: "b", count: 32) },
            transport: { req in try self.response(req, self.wire(), url: URL(string: "https://other.invalid/api/native/v1/marks")!) })
        do { _ = try await redirected.read(); XCTFail("Wrong origin accepted") } catch {}
    }

    func testWriteRequiresExactReceiptAndReadback() async throws {
        let entered = try XCTUnwrap(V2TrendFeed.date("2026-11-25T19:59:00.000Z"))
        let operation = V2SharedMarkPolicy.Request(operationID: UUID(), trendID: id, enteredAt: entered, marked: true)
        let provider = try V2SharedMarksHTTPProvider(approvedOrigin: origin, credential: { String(repeating: "c", count: 32) },
            transport: { req in
                XCTAssertEqual(req.httpMethod, "POST")
                let body = try XCTUnwrap(req.httpBody)
                let echoed = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
                XCTAssertEqual((echoed["operation_id"] as? String)?.lowercased(), operation.operationID.uuidString.lowercased())
                XCTAssertEqual(echoed["trend_id"] as? String, self.id)
                return try self.response(req, ["schema": self.schema, "request": echoed, "persisted": true, "snapshot": self.wire()])
            })
        let receipt = try await provider.set(operation)
        let episode = V2SharedMarkPolicy.Episode(id: id, rank: 1, enteredAt: entered)
        XCTAssertTrue(V2SharedMarkPolicy.confirms(receipt, request: operation, episode: episode,
                       now: try XCTUnwrap(V2TrendFeed.date(stamp))))
        let bad = try V2SharedMarksHTTPProvider(approvedOrigin: origin, credential: { String(repeating: "c", count: 32) },
            transport: { req in
                let body = try XCTUnwrap(req.httpBody)
                var echoed = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
                echoed["operation_id"] = UUID().uuidString
                return try self.response(req, ["schema": self.schema, "request": echoed, "persisted": true, "snapshot": self.wire()])
            })
        do { _ = try await bad.set(operation); XCTFail("Wrong receipt accepted") } catch {}
    }
}
