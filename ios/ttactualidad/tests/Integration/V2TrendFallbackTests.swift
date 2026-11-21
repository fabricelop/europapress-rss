import Foundation
import XCTest
@testable import TTActualidad

final class V2TrendFallbackTests: XCTestCase {
    private let trendID = "trv2-6649ff5be4cf978f9506f316"

    func testUsesOnlyV2IdentityAndKeepsEditorialText() throws {
        let source = """
        {"captured_at":"2026-11-21T22:02:43.367801+00:00","items":[
          {"rank":2,"name":"Celta","trend_id":"trv2-6649ff5be4cf978f9506f316",
           "revision":1,"status":"explicada","status_label":"Explicada",
           "explanation":"El Celta juega contra el Real Madrid.",
           "image_available":true,"chat_url":"https://chatgpt.com/c/valid",
           "captured_at":"2026-11-21T21:13:18.100000+00:00"}]}
        """
        let path = "v2/ttendencias/generated-images/" + trendID + "-r1-a123456789abcde.png"
        let images = [trendID: V2TrendFeed.ImageEntry(revision: 1, path: path)]
        let (items, radarAt) = try V2TrendFeed.decode(Data(source.utf8), images: images)
        XCTAssertEqual(items.count, 1)
        XCTAssertEqual(items[0].id, trendID)
        XCTAssertEqual(items[0].rank, 2)
        XCTAssertEqual(items[0].revision, 1)
        XCTAssertTrue(items[0].isExplained)
        XCTAssertTrue(items[0].imageAvailable)
        XCTAssertEqual(items[0].imageURL?.absoluteString, V2TrendFeed.base + path)
        XCTAssertNotNil(items[0].explainedAt)
        XCTAssertNotNil(radarAt)
    }

    func testRejectsMixedV1OrStaleImageRevision() throws {
        let data = Data("""
        {"items":[{"rank":1,"name":"Celta","trend_id":"a232007685bb",
          "revision":0,"status":"pendiente"}]}
        """.utf8)
        XCTAssertThrowsError(try V2TrendFeed.decode(data, images: [:]))
        let image = V2TrendFeed.ImageEntry(
            revision: 2,
            path: "v2/ttendencias/generated-images/" + trendID + "-r2-abcdef.png")
        XCTAssertNil(V2TrendFeed.imageURL(for: trendID, revision: 1, entry: image))
    }

    func testImageLedgerOnlyAcceptsMatchingRevision() throws {
        let data = Data("""
        {"step":"04_editorial_queue","items":{
          "trv2-6649ff5be4cf978f9506f316":{"revision":2,"capture":{
            "image":{"revision":1,"path":"v2/ttendencias/generated-images/old.png"}}}}}
        """.utf8)
        XCTAssertTrue(try V2TrendFeed.imageEntries(data).isEmpty)
    }
}
