import Foundation
import XCTest
@testable import TTActualidad

@MainActor
final class V2LoginDiagnosticsTests: XCTestCase {
    func testConnectionProbeUsesNoCredentials() async {
        let client = V2OriginalSession { request in
            XCTAssertEqual(request.url?.path, "/api/me")
            XCTAssertNil(request.httpBody)
            XCTAssertNil(request.value(forHTTPHeaderField: "Cookie"))
            XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"))
            return (Data("{\"error\":\"unauthorized\"}".utf8),
                    HTTPURLResponse(url: request.url!, statusCode: 401, httpVersion: nil,
                                    headerFields: ["Content-Type": "application/json"])!)
        }
        await client.checkConnection()
        XCTAssertTrue(client.connectionCheck.contains("C401 esperado"))
        XCTAssertFalse(client.authenticated)
    }

    func testNetworkAndPasswordErrorsAreDistinct() async {
        let network = V2OriginalSession { _ in
            throw URLError(.serverCertificateUntrusted)
        }
        await network.login(String(repeating: "p", count: 20))
        XCTAssertTrue(network.notice.contains("TLS"))
        XCTAssertFalse(network.authenticated)
        let rejected = V2OriginalSession { request in
            (Data("{\"ok\":false}".utf8),
             HTTPURLResponse(url: request.url!, statusCode: 401, httpVersion: nil,
                             headerFields: ["Content-Type": "application/json"])!)
        }
        await rejected.login(String(repeating: "p", count: 20))
        XCTAssertTrue(rejected.notice.contains("L401"))
        XCTAssertFalse(rejected.authenticated)
    }

    func testHTMLAndMissingCookieDoNotCountAsBadPassword() async {
        let blocked = V2OriginalSession { request in
            (Data("<html>Access denied</html>".utf8),
             HTTPURLResponse(url: request.url!, statusCode: 403, httpVersion: nil,
                             headerFields: ["Content-Type": "text/html"])!)
        }
        await blocked.login(String(repeating: "p", count: 20))
        XCTAssertTrue(blocked.notice.contains("LFORMAT"))
        let noCookie = V2OriginalSession { request in
            (Data("{\"ok\":true}".utf8),
             HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil,
                             headerFields: ["Content-Type": "application/json"])!)
        }
        await noCookie.login(String(repeating: "p", count: 20))
        XCTAssertTrue(noCookie.notice.contains("LCOOKIE"))
        XCTAssertFalse(noCookie.authenticated)
    }
}
