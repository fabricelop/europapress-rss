import Foundation
import XCTest
@testable import TTActualidad

final class V2NativeComposerTests: XCTestCase {
    func testNativeTextIsSameAsXAndExcludesDossier() throws {
        let id = "trv2-6649ff5be4cf978f9506f316"
        let raw = """
        ESTADO_CAUSA: CONFIRMADA
        Explicación principal para X
        Writing

        El Celta gana el partido de liga y consigue tres puntos tras un gol decisivo en el último minuto.

        Investigación y fuentes
        Este expediente no debe aparecer en la app.
        """
        let row: [String: Any] = ["trend_id": id, "revision": 1, "rank": 1, "name": "Celta", "status": "explicada", "explanation": raw]
        let data = try JSONSerialization.data(withJSONObject: ["items": [row]])
        let item = try XCTUnwrap(V2TrendFeed.decode(data, images: [:]).0.first)
        let draft = try XCTUnwrap(V2NativeComposer.post(item))
        XCTAssertEqual(V2NativeComposer.display(item), draft)
        XCTAssertTrue(draft.hasPrefix("TT#1 CELTA"))
        XCTAssertTrue(draft.hasSuffix("/tendencias/" + id))
        XCTAssertFalse(draft.contains("Investigación"))
        XCTAssertFalse(draft.contains("ESTADO_CAUSA"))
        XCTAssertFalse(draft.contains("expediente"))
    }

    func testBOLPromptRequiresFreshCompleteSelectionAndDoesNotClaimPersistence() throws {
        let rows: [[String: Any]] = (1...30).map { rank in
            ["trend_id": "trv2-" + String(format: "%024x", rank), "revision": 1,
             "rank": rank, "name": "Tendencia \(rank)", "status": "explicada"]
        }
        let data = try JSONSerialization.data(withJSONObject: ["items": rows])
        let items = try V2TrendFeed.decode(data, images: [:]).0
        let selected = Set([items[0].id])
        let now = Date()
        XCTAssertNil(V2MobileBulletinPrompt.build(items: items, selected: selected, capturedAt: nil, now: now))
        XCTAssertNil(V2MobileBulletinPrompt.build(items: items, selected: selected, capturedAt: now.addingTimeInterval(-3000), now: now))
        XCTAssertNil(V2MobileBulletinPrompt.build(items: Array(items.dropLast()), selected: selected, capturedAt: now, now: now))
        let prompt = try XCTUnwrap(V2MobileBulletinPrompt.build(items: items, selected: selected, capturedAt: now, now: now))
        XCTAssertTrue(prompt.contains(items[0].id))
        XCTAssertFalse(prompt.contains(items[1].id))
        XCTAssertTrue(prompt.contains("BORRADOR NO GUARDADO"))
        XCTAssertTrue(prompt.contains("QUEUED o RUNNING"))
    }
}
