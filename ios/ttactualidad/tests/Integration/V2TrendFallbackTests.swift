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

    func testXDraftExtractsOnlySocialPostNotEditorialDossier() throws {
        let dossier = """
        ESPI — Carlos Espí decide el partido

        Explicación principal — apta para X
        :::writing{variant="social_post" id="58341"}
        Espí marca en el minuto 85 y da la victoria al Real Madrid contra el Celta (2-1).
        :::

        84 caracteres · Sin hashtags

        Contexto de la noticia
        Este párrafo contiene fuentes y nunca debe llegar a X.
        """
        let draft = try XCTUnwrap(V2TrendXDraft.post(from: dossier, trendID: trendID))
        XCTAssertTrue(draft.hasPrefix("Espí marca en el minuto 85"))
        XCTAssertFalse(draft.contains("Contexto de la noticia"))
        XCTAssertFalse(draft.contains("84 caracteres"))
        XCTAssertTrue(draft.hasSuffix("https://ttactualidad.rainyraven22.chatgpt.site/tendencias/" + trendID))
        XCTAssertLessThanOrEqual(TTActualidadXPost.weight(draft), 280)
    }

    func testXDraftRecognizesOlderWritingFormat() throws {
        let dossier = """
        Mbappé — falla un penalti

        Explicación principal — apta para X
        Writing

        Mbappé falla un penalti ante el Celta y pierde la ocasión de empatar.

        71 caracteres · Sin hashtags

        Explicación ampliada — para LISTAS
        Esto es información privada de la ficha editorial.
        """
        let draft = try XCTUnwrap(V2TrendXDraft.post(from: dossier, trendID: trendID))
        XCTAssertTrue(draft.hasPrefix("Mbappé falla un penalti"))
        XCTAssertFalse(draft.contains("Explicación ampliada"))
        XCTAssertFalse(draft.contains("71 caracteres"))
    }

    func testXDraftRefusesDossierWithoutApprovedXText() {
        XCTAssertNil(V2TrendXDraft.post(from: "Investigación pendiente de contrastar", trendID: trendID))
    }

    func testPermanentLinkRejectsMixedV1Identity() {
        XCTAssertNil(V2TrendXDraft.permalink(for: "a232007685bb"))
        XCTAssertEqual(V2TrendXDraft.permalink(for: trendID),
                       "https://ttactualidad.rainyraven22.chatgpt.site/tendencias/" + trendID)
    }

    func testMobileRePromptUsesDedicatedV2GithubIssueAndExactRevision() throws {
        let source = """
        {"captured_at":"2026-11-22T14:00:00Z","items":[
          {"rank":4,"name":"Villarreal","trend_id":"trv2-6649ff5be4cf978f9506f316",
           "revision":3,"status":"explicada","explanation":"Explicación existente"}]}
        """
        let item = try XCTUnwrap(V2TrendFeed.decode(Data(source.utf8), images: [:]).0.first)
        let prompt = V2MobileRePrompt.build(item)
        XCTAssertTrue(prompt.contains("TT_ACTUALIDAD_V2_REI_T_GITHUB_V1"))
        XCTAssertTrue(prompt.contains("TT_V2_MOBILE_RE_REQUEST_V1"))
        XCTAssertTrue(prompt.contains("issue EXCLUSIVO #538"))
        XCTAssertTrue(prompt.contains("\"trend_id\":\"" + trendID + "\",\"base_revision\":3,\"intent\":\"rei-t\""))
        XCTAssertTrue(prompt.contains("reiniciar la revisión a 4"))
        XCTAssertTrue(prompt.contains("ALREADY_APPLIED"))
        XCTAssertTrue(prompt.contains("REI-T APLICADO EN V2"))
        XCTAssertTrue(prompt.contains("PENDIENTE DE RECIBO"))
        XCTAssertTrue(prompt.contains("no la dupliques"))
        XCTAssertTrue(prompt.contains("NO sustituyas el REI-T por una investigación"))
        XCTAssertTrue(prompt.contains("La marca roja privada de D1 no se cambia"))
        XCTAssertTrue(prompt.contains("state=APPLIED o ALREADY_APPLIED"))
        XCTAssertFalse(prompt.contains("NO se ha encolado ni asociado a V2"))
        XCTAssertFalse(prompt.contains("trends/editorial-queue.json"))
    }
}
