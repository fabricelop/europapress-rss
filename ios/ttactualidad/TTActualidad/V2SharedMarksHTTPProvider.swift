import Foundation

// Contract for an explicitly approved private native API. This client has
// no built-in endpoint or credentials and is not installed in the dashboard.
// The server must implement authorization, original D1 rules and durable
// receipts. Never point this client at an administrative SQL API or a proxy.
@MainActor
final class V2SharedMarksHTTPProvider: V2SharedMarksProvider {
    enum ProviderError: Error {
        case invalidConfiguration, invalidCredential, invalidResponse, rejected, incomplete, mismatchedReceipt
    }

    typealias Transport = (URLRequest) async throws -> (Data, URLResponse)
    private let endpoint: URL
    private let credential: () async throws -> String
    private let transport: Transport
    private static let schema = "TT_V2_NATIVE_MARKS_V1"

    init(approvedOrigin: URL, credential: @escaping () async throws -> String,
         transport: Transport? = nil) throws {
        guard let parts = URLComponents(url: approvedOrigin, resolvingAgainstBaseURL: false),
              parts.scheme == "https", let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
              parts.path.isEmpty || parts.path == "/" else {
            throw ProviderError.invalidConfiguration
        }
        self.endpoint = approvedOrigin.appendingPathComponent("api/native/v1/marks")
        self.credential = credential
        if let transport {
            self.transport = transport
        } else {
            let configuration = URLSessionConfiguration.ephemeral
            configuration.urlCache = nil
            configuration.httpCookieStorage = nil
            configuration.httpShouldSetCookies = false
            configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
            configuration.timeoutIntervalForRequest = 15
            configuration.timeoutIntervalForResource = 25
            let session = URLSession(configuration: configuration, delegate: NoRedirect(), delegateQueue: nil)
            self.transport = { request in try await session.data(for: request) }
        }
    }

    private final class NoRedirect: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask,
                        willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest,
                        completionHandler: @escaping (URLRequest?) -> Void) {
            completionHandler(nil)
        }
    }

    private struct SnapshotWire: Decodable {
        let schema: String
        let complete: Bool
        let captured_at: String
        let marks: [String: String]
    }
    private struct SetWire: Codable, Equatable {
        let operation_id: UUID
        let trend_id: String
        let entered_top30_at: String
        let marked: Bool
    }
    private struct ReceiptWire: Decodable {
        let schema: String
        let request: SetWire
        let persisted: Bool
        let snapshot: SnapshotWire
    }

    private func snapshot(_ wire: SnapshotWire) throws -> V2SharedMarkPolicy.Snapshot {
        guard wire.schema == Self.schema, wire.complete,
              let capturedAt = V2TrendFeed.date(wire.captured_at), wire.marks.count <= 1000 else {
            throw ProviderError.incomplete
        }
        var marks: [String: Date] = [:]
        for (id, stamp) in wire.marks {
            guard V2TrendFeed.validID(id), let date = V2TrendFeed.date(stamp), date <= capturedAt else {
                throw ProviderError.invalidResponse
            }
            marks[id] = date
        }
        return .init(capturedAt: capturedAt, marks: marks, complete: true)
    }

    private func exchange(method: String, body: Data? = nil) async throws -> Data {
        let token = try await credential()
        guard (24...4096).contains(token.utf8.count),
              token.unicodeScalars.allSatisfy({ (33...126).contains(Int($0.value)) }) else {
            throw ProviderError.invalidCredential
        }
        var request = URLRequest(url: endpoint, cachePolicy: .reloadIgnoringLocalCacheData,
                                 timeoutInterval: 15)
        request.httpMethod = method
        request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("no-store", forHTTPHeaderField: "Cache-Control")
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = body
        }
        let (data, response) = try await transport(request)
        guard let http = response as? HTTPURLResponse, http.url == endpoint else {
            throw ProviderError.invalidResponse
        }
        guard http.statusCode == 200 else { throw ProviderError.rejected }
        guard http.mimeType?.lowercased() == "application/json",
              !data.isEmpty, data.count <= 200_000 else { throw ProviderError.invalidResponse }
        return data
    }

    func read() async throws -> V2SharedMarkPolicy.Snapshot {
        let data = try await exchange(method: "GET")
        return try snapshot(JSONDecoder().decode(SnapshotWire.self, from: data))
    }

    func set(_ request: V2SharedMarkPolicy.Request) async throws -> V2SharedMarkPolicy.Receipt {
        guard V2TrendFeed.validID(request.trendID) else { throw ProviderError.invalidConfiguration }
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let outgoing = SetWire(operation_id: request.operationID, trend_id: request.trendID,
                               entered_top30_at: formatter.string(from: request.enteredAt), marked: request.marked)
        let data = try await exchange(method: "POST", body: JSONEncoder().encode(outgoing))
        let reply = try JSONDecoder().decode(ReceiptWire.self, from: data)
        guard reply.schema == Self.schema, reply.request == outgoing, reply.persisted else {
            throw ProviderError.mismatchedReceipt
        }
        return .init(request: request, persisted: true, snapshot: try snapshot(reply.snapshot))
    }
}
