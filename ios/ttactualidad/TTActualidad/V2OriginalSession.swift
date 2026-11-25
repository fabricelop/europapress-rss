import Foundation
import CryptoKit
import SwiftUI

// Official existing V2 origin only. No alternate host, proxy, trust override,
// shared/admin credential or database connection. Login is explicit and
// uses the user's existing V2 password, held in memory only during login.
@MainActor
final class V2OriginalSession: ObservableObject, V2SharedMarksProvider {
    enum Failure: Error, Equatable {
        case invalidResponse, unauthorized, refused, staleRanking, unconfirmed
        case loginHTTP(Int), loginFormat, loginRedirect, loginCookie, loginSession
    }

    static let origin = "https://ttactualidad-v2-private-test.fabricelop.workers.dev"
    @Published private(set) var authenticated = false
    @Published private(set) var publicationCount: Int?
    @Published private(set) var newsPublicationCount: Int?
    @Published private(set) var newsPage: V2OriginalNewsPage?
    @Published private(set) var newsLoading = false
    @Published private(set) var newsNotice = "Noticias privadas no disponibles."
    @Published private(set) var notice = "Sin sesión privada de V2."
    @Published private(set) var busy = false
    @Published private(set) var connectionCheck = ""
    @Published private(set) var actionBusy = false
    private var revisions: [String: Int] = [:]
    private var submitted = Set<String>()
    private var manualCatalog: [String: V2ManualImageRecord]?
    private var manualCatalogAt: Date?

    typealias Transport = (URLRequest) async throws -> (Data, URLResponse)
    private let transport: Transport
    private var cookie: String?
    private var generation = UUID()
    private var entries: [String: String] = [:]
    private var rankingAt: Date?
    private var rankedAt: Date?

    private final class NoRedirect: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask,
                        willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest,
                        completionHandler: @escaping (URLRequest?) -> Void) {
            completionHandler(nil)
        }
    }

    init(transport: Transport? = nil) {
        if let transport { self.transport = transport }
        else {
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

    private func clear() {
        generation = UUID()
        cookie = nil
        authenticated = false
        entries.removeAll()
        revisions.removeAll()
        rankingAt = nil
        rankedAt = nil
        publicationCount = nil
        newsPublicationCount = nil
        newsPage = nil
        manualCatalog = nil
        manualCatalogAt = nil
        newsNotice = "Noticias privadas no disponibles."
    }

    private func exchange(_ path: String, body: [String: Any]? = nil, login: Bool = false, image: Bool = false, bolImage: Bool = false)
    async throws -> (Data, HTTPURLResponse) {
        guard path.hasPrefix("/api/"), let url = URL(string: Self.origin + path),
              login || cookie != nil else { throw Failure.unauthorized }
        let current = generation
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
        request.setValue(image ? "image/png, image/jpeg, image/webp" : "application/json", forHTTPHeaderField: "Accept")
        request.setValue("no-store", forHTTPHeaderField: "Cache-Control")
        if let cookie, !login { request.setValue("__Host-ttv2=" + cookie, forHTTPHeaderField: "Cookie") }
        if let body {
            request.httpMethod = "POST"
            request.setValue(Self.origin, forHTTPHeaderField: "Origin")
            request.setValue("1", forHTTPHeaderField: "x-ttv2-action")
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        do {
            let (data, response) = try await transport(request)
            guard current == generation, let http = response as? HTTPURLResponse else { throw Failure.invalidResponse }
            if login {
                guard http.url == url, !(300...399).contains(http.statusCode) else { throw Failure.loginRedirect }
                guard http.statusCode == 200 else {
                    if http.mimeType?.lowercased() != "application/json" && [401, 403].contains(http.statusCode) {
                        throw Failure.loginFormat
                    }
                    throw Failure.loginHTTP(http.statusCode)
                }
                guard http.mimeType?.lowercased() == "application/json" else { throw Failure.loginFormat }
            }
            guard http.url == url else { throw Failure.invalidResponse }
            if http.statusCode == 401 || http.statusCode == 403 {
                throw Failure.unauthorized
            }
            guard http.statusCode == 200 || http.statusCode == 202 else { throw Failure.refused }
            if image {
                guard ["image/png", "image/jpeg", "image/webp"].contains(http.mimeType?.lowercased() ?? ""),
                      (100_000...8_388_608).contains(data.count) else { throw Failure.invalidResponse }
                if !bolImage {
                    let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
                    guard http.value(forHTTPHeaderField: "ETag") == "\"" + digest + "\"" else { throw Failure.invalidResponse }
                }
            } else {
                guard http.mimeType?.lowercased() == "application/json",
                      !data.isEmpty, data.count <= 2_000_000 else { throw Failure.invalidResponse }
            }
            return (data, http)
        } catch {
            // A transport, TLS, redirect or expired session failure invalidates
            // private data. Never retry a mutating request automatically.
            if current == generation {
                if (error as? Failure) != .refused {
                    clear()
                    notice = "Conexión privada no disponible. Comprueba la autorización del acceso o inicia sesión de nuevo."
                }
            }
            throw error
        }
    }

    private func object(_ data: Data) throws -> [String: Any] {
        guard let value = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw Failure.invalidResponse
        }
        return value
    }

    func login(_ password: String) async {
        guard !busy else { return }
        guard (16...256).contains(password.utf16.count) else {
            notice = "La contraseña debe tener entre 16 y 256 caracteres."
            return
        }
        clear()
        connectionCheck = ""
        busy = true
        defer { busy = false }
        do {
            let (data, response) = try await exchange("/api/login", body: ["password": password], login: true)
            guard try object(data)["ok"] as? Bool == true,
                  let header = response.value(forHTTPHeaderField: "Set-Cookie") else { throw Failure.loginCookie }
            let parts = header.split(separator: ";").map { $0.trimmingCharacters(in: .whitespaces) }
            guard let first = parts.first, first.hasPrefix("__Host-ttv2="),
                  parts.contains(where: { $0.lowercased() == "secure" }),
                  parts.contains(where: { $0.lowercased() == "httponly" }),
                  parts.contains(where: { $0.lowercased() == "path=/" }),
                  parts.contains(where: { $0.lowercased() == "samesite=strict" }),
                  !parts.contains(where: { $0.lowercased().hasPrefix("domain=") }) else {
                throw Failure.loginCookie
            }
            let token = String(first.dropFirst("__Host-ttv2=".count))
            guard token.range(of: #"^v1\.[0-9]{13}\.[A-Za-z0-9_-]{16,64}\.[A-Za-z0-9_-]{43}$"#,
                              options: .regularExpression) != nil,
                  let expiry = Double(token.split(separator: ".")[1]),
                  expiry / 1000 > Date().timeIntervalSince1970 else { throw Failure.loginCookie }
            cookie = token
            do {
                let (me, _) = try await exchange("/api/me")
                guard try object(me)["authenticated"] as? Bool == true else { throw Failure.loginSession }
            } catch let error as URLError {
                throw error
            } catch {
                throw Failure.loginSession
            }
            authenticated = true
            notice = "Sesión privada V2 confirmada."
        } catch {
            clear()
            notice = Self.loginMessage(error)
        }
    }

    func logout() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        if cookie != nil { _ = try? await exchange("/api/logout", body: [:]) }
        clear()
        notice = "Sesión privada cerrada en este iPhone."
    }

    func ranking() async throws -> Data {
        guard authenticated, !actionBusy else { throw Failure.unauthorized }
        entries.removeAll()
        revisions.removeAll()
        rankingAt = nil
        rankedAt = nil
        let (data, _) = try await exchange("/api/state/web-top30.json")
        let root = try object(data)
        guard root["project"] as? String == "ttactualidad-v2", root["country"] as? String == "ES",
              let rows = root["items"] as? [[String: Any]], root["count"] as? Int == 30, rows.count == 30,
              let captured = V2TrendFeed.date(root["captured_at"] as? String),
              (-30.0...2700.0).contains(Date().timeIntervalSince(captured)) else { throw Failure.staleRanking }
        var next: [String: String] = [:]
        var nextRevisions: [String: Int] = [:]
        var ranks = Set<Int>()
        for row in rows {
            guard let id = row["trend_id"] as? String, V2TrendFeed.validID(id), next[id] == nil,
                  let rank = row["rank"] as? Int, (1...30).contains(rank), ranks.insert(rank).inserted,
                  let stamp = row["entered_top30_at"] as? String, let entered = V2TrendFeed.date(stamp),
                  entered <= captured, let rev = row["revision"] as? Int, rev > 0 else {
                throw Failure.staleRanking
            }
            next[id] = stamp
            nextRevisions[id] = rev
        }
        entries = next
        revisions = nextRevisions
        rankingAt = captured
        rankedAt = Date()
        return data
    }

    func read() async throws -> V2SharedMarkPolicy.Snapshot {
        guard authenticated, entries.count == 30, let rankingAt, let rankedAt,
              Date().timeIntervalSince(rankingAt) <= 2700,
              Date().timeIntervalSince(rankedAt) <= 180 else { throw Failure.staleRanking }
        let (data, _) = try await exchange("/api/marks")
        let root = try object(data)
        guard let wire = root["marks"] as? [String: String], wire.count <= 1000,
              let captured = V2TrendFeed.date(root["captured_at"] as? String),
              captured >= rankingAt, (-30.0...120.0).contains(Date().timeIntervalSince(captured)) else {
            throw Failure.invalidResponse
        }
        var marks: [String: Date] = [:]
        for (id, stamp) in wire {
            guard V2TrendFeed.validID(id), let date = V2TrendFeed.date(stamp), date <= captured else {
                throw Failure.invalidResponse
            }
            marks[id] = date
        }
        // The existing GET returns the entire red_marks map, not a page.
        return .init(capturedAt: captured, marks: marks, complete: true)
    }

    func set(_ request: V2SharedMarkPolicy.Request) async throws -> V2SharedMarkPolicy.Receipt {
        guard authenticated, let originalStamp = entries[request.trendID],
              V2TrendFeed.date(originalStamp) == request.enteredAt,
              let rankedAt, Date().timeIntervalSince(rankedAt) <= 120 else { throw Failure.staleRanking }
        let (data, _) = try await exchange("/api/marks", body: [
            "trend_id": request.trendID, "entered_top30_at": originalStamp, "marked": request.marked
        ])
        let reply = try object(data)
        guard reply["ok"] as? Bool == true, reply["trend_id"] as? String == request.trendID,
              reply["marked"] as? Bool == request.marked else { throw Failure.unconfirmed }
        if request.marked {
            guard let stamp = V2TrendFeed.date(reply["marked_at"] as? String), stamp >= request.enteredAt else {
                throw Failure.unconfirmed
            }
        } else {
            guard reply["marked_at"] is NSNull else { throw Failure.unconfirmed }
        }
        let snapshot = try await read()
        let episode = V2SharedMarkPolicy.Episode(id: request.trendID, rank: 1, enteredAt: request.enteredAt)
        guard V2SharedMarkPolicy.state(for: episode, snapshot: snapshot, now: Date()) ==
              (request.marked ? .marked : .unmarked) else { throw Failure.unconfirmed }
        // operationID is only a local correlation, not a server-issued
        // idempotency receipt. Persisted means official ACK + exact readback.
        return .init(request: request, persisted: true, snapshot: snapshot)
    }

    func refreshPublicationCount() async {
        publicationCount = nil
        guard authenticated, !actionBusy else { return }
        do {
            let (data, _) = try await exchange("/api/publication-count")
            let root = try object(data)
            guard let count = root["count"] as? Int, (0...500).contains(count),
                  root["window_hours"] as? Int == 24,
                  let events = root["events"] as? [[String: Any]], events.count == count else {
                throw Failure.invalidResponse
            }
            publicationCount = count
        } catch { publicationCount = nil }
    }

    func refreshNews(query: String = "", page: Int = 1) async {
        guard authenticated, !newsLoading, page > 0 else { return }
        newsLoading = true
        defer { newsLoading = false }
        newsPage = nil
        do {
            var parts = URLComponents()
            parts.path = "/api/news-master"
            parts.queryItems = [.init(name: "q", value: String(query.prefix(120))),
                                .init(name: "page", value: String(page))]
            guard let path = parts.string else { throw Failure.invalidResponse }
            let (data, _) = try await exchange(path)
            let value = try V2OriginalNewsPage.decode(data)
            guard authenticated else { throw Failure.unauthorized }
            newsPage = value
        } catch {
            newsPage = nil
            newsNotice = "No se pudo consultar la lista privada de Noticias."
        }
    }

    func refreshNewsPublicationCount() async {
        newsPublicationCount = nil
        guard authenticated else { return }
        do {
            let (data, _) = try await exchange("/api/news-master-publications")
            let value = try object(data)
            guard let count = value["count"] as? Int, count >= 0,
                  value["window_hours"] as? Int == 24,
                  let events = value["events"] as? [[String: Any]], events.count == count else {
                throw Failure.invalidResponse
            }
            newsPublicationCount = count
        } catch { newsPublicationCount = nil }
    }

    func trendImage(_ item: V2TrendRecord) async throws -> Data {
        guard authenticated, item.imageAvailable, revisions[item.id] == item.revision, V2TrendFeed.validID(item.id),
              (1...100000).contains(item.revision),
              let stamp = entries[item.id], V2TrendFeed.date(stamp) == item.enteredAt,
              let rankedAt, Date().timeIntervalSince(rankedAt) <= 180 else { throw Failure.staleRanking }
        if let manual = item.manualImage {
            guard manualCatalog?[manual.key] == manual,
                  item.publicImageVisible != nil, !item.imageSuppressed, !item.reInProgress else {
                throw Failure.staleRanking
            }
            try await checkManualState(item, stamp: stamp)
            let data = try await readManualAsset(manual)
            try await checkManualState(item, stamp: stamp)
            guard authenticated, entries[item.id] == stamp, revisions[item.id] == item.revision else {
                throw Failure.staleRanking
            }
            return data
        }
        let (data, _) = try await exchange("/api/image/" + item.id + "?revision=" + String(item.revision), image: true)
        guard authenticated, entries[item.id] == stamp else { throw Failure.staleRanking }
        return data
    }

    enum TrendAction: String { case pu, rex, retryImage, showImage, hideImage, restoreImage }

    func available(_ item: V2TrendRecord, _ action: TrendAction) -> Bool {
        let key = item.id + ":" + String(item.revision) + ":" + action.rawValue
        guard authenticated, !busy, !actionBusy, revisions[item.id] == item.revision,
              let stamp = entries[item.id], let entered = item.enteredAt,
              V2TrendFeed.date(stamp) == entered,
              let rankedAt, Date().timeIntervalSince(rankedAt) <= 120,
              !item.reInProgress else { return false }
        if action == .rex && item.status == "incidencia" {
            return ["in_progress", "capture_recovery", "cancelled", "captured_review", "ready", "published"].contains(item.editorialStatus ?? "") && !submitted.contains(key)
        }
        guard item.status == "explicada" else { return false }
        switch action {
        case .pu, .rex: return !submitted.contains(key)
        case .retryImage: return item.imageIncident && !item.imageAvailable && !item.imageInProgress && !submitted.contains(key)
        case .showImage, .hideImage: return item.publicImageVisible != nil && item.imageAvailable && !item.imageSuppressed
        case .restoreImage: return item.publicImageVisible != nil && item.imageSuppressed
        }
    }

    func trendAction(_ item: V2TrendRecord, action: TrendAction, hints: String = "") async throws {
        guard available(item, action), let stamp = entries[item.id] else { throw Failure.staleRanking }
        actionBusy = true
        defer { actionBusy = false }
        let key = item.id + ":" + String(item.revision) + ":" + action.rawValue
        var body: [String: Any] = ["trend_id": item.id, "revision": item.revision]
        let path: String
        switch action {
        case .pu:
            let event = UUID().uuidString.lowercased()
            body["event_id"] = event
            body["entered_top30_at"] = stamp
            // Fence ambiguous receipts for this revision. Do not resend automatically.
            submitted.insert(key)
            publicationCount = nil
            let (data, _) = try await exchange("/api/publication-count", body: body)
            let reply = try object(data)
            guard reply["marked_red"] as? Bool == true,
                  let count = reply["count"] as? Int, (0...500).contains(count),
                  let events = reply["events"] as? [[String: Any]], events.count == count,
                  events.contains(where: { $0["event_id"] as? String == event &&
                      $0["trend_id"] as? String == item.id && $0["revision"] as? Int == item.revision }) else {
                throw Failure.unconfirmed
            }
            publicationCount = count
            return
        case .rex:
            let text = hints.trimmingCharacters(in: .whitespacesAndNewlines)
            guard (10...1200).contains(text.count) else { throw Failure.invalidResponse }
            if item.status == "incidencia" {
                path = "/api/incident-rex"
            } else {
                path = "/api/re-explain"
                body["entered_top30_at"] = stamp
                body["mode"] = "x"
            }
            body["hints"] = text
        case .retryImage: path = "/api/trend-image-retry"
        case .showImage:
            path = "/api/image-visibility"
            body["scope"] = "public"
            body["visible"] = !(item.publicImageVisible ?? false)
        case .hideImage, .restoreImage:
            path = "/api/image-visibility"
            body["scope"] = "both"
            body["hidden"] = action == .hideImage
        }
        if action == .rex || action == .retryImage { submitted.insert(key) }
        let (data, _) = try await exchange(path, body: body)
        let reply = try object(data)
        guard reply["ok"] as? Bool == true, reply["trend_id"] as? String == item.id else {
            throw Failure.unconfirmed
        }
        switch action {
        case .rex:
            guard reply["queued"] as? Bool == true, reply["base_revision"] as? Int == item.revision,
                  (item.status == "incidencia" || reply["mode"] as? String == "x") else { throw Failure.unconfirmed }
        case .retryImage:
            guard reply["queued"] as? Bool == true, reply["revision"] as? Int == item.revision else {
                throw Failure.unconfirmed
            }
        case .showImage:
            guard reply["revision"] as? Int == item.revision, reply["scope"] as? String == "public",
                  (reply["visible"] as? Bool) == (body["visible"] as? Bool) else { throw Failure.unconfirmed }
        case .hideImage, .restoreImage:
            guard reply["revision"] as? Int == item.revision, reply["scope"] as? String == "both",
                  reply["hidden"] as? Bool == (action == .hideImage) else { throw Failure.unconfirmed }
        case .pu: break
        }
    }

    func newsAction(_ item: V2OriginalNewsPage.Article, action: String, query: String) async throws {
        guard authenticated, !actionBusy, !newsLoading,
              let current = newsPage, current.items.contains(where: { $0.id == item.id &&
                  $0.marked_red == item.marked_red && $0.published_at == item.published_at }),
              ["red", "suppress", "published"].contains(action),
              action == "red" || item.published_at == nil else { throw Failure.staleRanking }
        actionBusy = true
        defer { actionBusy = false }
        var body: [String: Any] = ["id": item.id, "action": action]
        if action == "red" { body["value"] = !item.marked_red }
        newsPage = nil
        let (data, _) = try await exchange("/api/news-master-action", body: body)
        let reply = try object(data)
        guard reply["ok"] as? Bool == true, reply["id"] as? String == item.id else { throw Failure.unconfirmed }
        if action == "red" {
            guard reply["marked_red"] as? Bool == !item.marked_red else { throw Failure.unconfirmed }
        } else if action == "published" {
            guard reply["marked_red"] as? Bool == true else { throw Failure.unconfirmed }
        } else {
            guard reply["action"] as? String == "suppress" else { throw Failure.unconfirmed }
        }
        await refreshNews(query: query, page: current.page)
        if action == "published" { await refreshNewsPublicationCount() }
        guard let updated = newsPage else { throw Failure.unconfirmed }
        if action == "red" {
            guard updated.items.first(where: { $0.id == item.id })?.marked_red == !item.marked_red else { throw Failure.unconfirmed }
        } else if action == "published" {
            guard let row = updated.items.first(where: { $0.id == item.id }),
                  row.published_at != nil, row.marked_red else { throw Failure.unconfirmed }
        } else {
            guard !updated.items.contains(where: { $0.id == item.id }) else { throw Failure.unconfirmed }
        }
    }

    // V2's BOL image endpoint validates the article and its associated image.
    // Pinned originals also carry a SHA-256 prefix; never download the raw URL.
    func newsImage(_ item: V2OriginalNewsPage.Article) async throws -> Data {
        guard authenticated, item.origin == "trend_hourly", item.published_at == nil,
              item.id.range(of: #"^ttn2-[a-f0-9]{24}$"#, options: .regularExpression) != nil,
              let imageURL = item.image_url,
              newsPage?.items.contains(where: { $0.id == item.id && $0.image_url == imageURL && $0.published_at == nil }) == true,
              imageURL.hasPrefix(V2TrendFeed.base + "v2/ttendencias/generated-images/") else {
            throw Failure.staleRanking
        }
        let name = String(imageURL.dropFirst((V2TrendFeed.base + "v2/ttendencias/generated-images/").count))
        guard name.range(of: #"^trv2-[a-f0-9]{24}(?:-r[1-9][0-9]*-[a-f0-9]{24}\.(?:png|jpg|webp)|\.image)$"#,
                         options: .regularExpression) != nil else { throw Failure.invalidResponse }
        let (data, _) = try await exchange("/api/news-master-image/" + item.id, image: true, bolImage: true)
        if let match = name.range(of: #"[a-f0-9]{24}(?=\.(?:png|jpg|webp)$)"#, options: .regularExpression) {
            let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
            guard digest.hasPrefix(String(name[match])) else { throw Failure.invalidResponse }
        }
        guard authenticated, newsPage?.items.contains(where: {
            $0.id == item.id && $0.image_url == imageURL && $0.published_at == nil
        }) == true else { throw Failure.staleRanking }
        return data
    }

    // Same two fixed origins as the existing V2 web. The public Site receives
    // only a one-use ticket and selected image, never the V2 session cookie.
    private func siteExchange(_ path: String, upload: Data? = nil, boundary: String? = nil,
                              image: Bool = false) async throws -> (Data, HTTPURLResponse) {
        guard authenticated,
              path == "/api/manual-v2-image/catalog" || path == "/api/manual-v2-image" ||
              (image && path.hasPrefix("/images/v2-manual/")),
              let url = URL(string: V2ManualImageRecord.site + path) else { throw Failure.unauthorized }
        let current = generation
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 25)
        request.setValue(image ? "image/png, image/jpeg, image/webp" : "application/json", forHTTPHeaderField: "Accept")
        request.setValue("no-store", forHTTPHeaderField: "Cache-Control")
        if let upload, let boundary {
            request.httpMethod = "POST"
            request.setValue("multipart/form-data; boundary=" + boundary, forHTTPHeaderField: "Content-Type")
            request.httpBody = upload
        }
        let (data, response) = try await transport(request)
        guard current == generation, authenticated,
              let http = response as? HTTPURLResponse, http.url == url,
              [200, 201].contains(http.statusCode),
              !data.isEmpty, data.count <= (image ? 8_388_608 : 4_000_000) else {
            throw Failure.invalidResponse
        }
        if !image && http.mimeType?.lowercased() != "application/json" { throw Failure.invalidResponse }
        return (data, http)
    }

    func refreshManualCatalog() async -> [String: V2ManualImageRecord] {
        manualCatalog = nil
        manualCatalogAt = nil
        do {
            let (data, _) = try await siteExchange("/api/manual-v2-image/catalog")
            let catalog = try V2ManualImageRecord.catalog(data)
            guard authenticated else { return [:] }
            manualCatalog = catalog
            manualCatalogAt = Date()
            return catalog
        } catch { return [:] }
    }

    func canSaveManualImage(_ item: V2TrendRecord) -> Bool {
        let key = item.id + ":" + String(item.revision)
        guard authenticated, !busy, !actionBusy,
              revisions[item.id] == item.revision,
              let stamp = entries[item.id], let entered = item.enteredAt,
              V2TrendFeed.date(stamp) == entered,
              let rankedAt, Date().timeIntervalSince(rankedAt) <= 120,
              let manualCatalog, let manualCatalogAt, Date().timeIntervalSince(manualCatalogAt) <= 120,
              manualCatalog[key] == nil,
              item.status == "explicada", item.publicImageVisible != nil,
              !item.reInProgress, !item.imageSuppressed, !item.imageAvailable,
              !item.imageInProgress, !submitted.contains(key + ":manual") else { return false }
        return true
    }

    private func checkManualState(_ item: V2TrendRecord, stamp: String, requireNoImage: Bool = false,
                                  requirePrivate: Bool = false) async throws {
        let (fresh, _) = try await exchange("/api/state/web-top30.json")
        let root = try object(fresh)
        guard root["project"] as? String == "ttactualidad-v2",
              let rows = root["items"] as? [[String: Any]],
              let captured = V2TrendFeed.date(root["captured_at"] as? String),
              (-30.0...2700.0).contains(Date().timeIntervalSince(captured)),
              rows.contains(where: { row in
                  row["trend_id"] as? String == item.id &&
                  row["revision"] as? Int == item.revision &&
                  row["entered_top30_at"] as? String == stamp &&
                  row["status"] as? String == "explicada" &&
                  row["public_image_visible"] as? Bool != nil &&
                  row["image_suppressed"] as? Bool != true &&
                  row["re_in_progress"] as? Bool != true &&
                  (!requireNoImage || (row["image_available"] as? Bool != true &&
                      row["image_in_progress"] as? Bool != true)) &&
                  (!requirePrivate || row["public_image_visible"] as? Bool == false)
              }) else { throw Failure.staleRanking }
    }

    private func readManualAsset(_ record: V2ManualImageRecord) async throws -> Data {
        guard record.valid else { throw Failure.invalidResponse }
        let path = String(record.image_url.dropFirst(V2ManualImageRecord.site.count))
        let (data, response) = try await siteExchange(path, image: true)
        guard response.mimeType?.lowercased() == record.mime,
              V2ManualImageRecord.format(data) == record.mime,
              V2ManualImageRecord.digest(data) == record.sha256 else { throw Failure.invalidResponse }
        return data
    }

    func saveManualImage(_ item: V2TrendRecord, data: Data) async throws {
        guard canSaveManualImage(item), let stamp = entries[item.id],
              let mime = V2ManualImageRecord.format(data),
              let ext = V2ManualImageRecord.suffixes[mime] else { throw Failure.staleRanking }
        actionBusy = true
        defer { actionBusy = false }
        let hash = V2ManualImageRecord.digest(data)
        let key = item.id + ":" + String(item.revision)
        try await checkManualState(item, stamp: stamp, requireNoImage: true)
        let latest = await refreshManualCatalog()
        guard manualCatalog != nil, latest[key] == nil else { throw Failure.staleRanking }
        let (claim, _) = try await exchange("/api/manual-image-ticket", body: [
            "trend_id": item.id, "revision": item.revision, "sha256": hash, "mime": mime, "bytes": data.count
        ])
        let ticketReply = try object(claim)
        guard ticketReply["ok"] as? Bool == true, ticketReply["trend_id"] as? String == item.id,
              ticketReply["revision"] as? Int == item.revision,
              let ticket = ticketReply["ticket"] as? String,
              ticket.range(of: #"^[A-Za-z0-9_-]{43}$"#, options: .regularExpression) != nil,
              let expiry = ticketReply["expires_at_ms"] as? Double,
              expiry / 1000 > Date().timeIntervalSince1970 else { throw Failure.unconfirmed }
        let (visibility, _) = try await exchange("/api/image-visibility", body: [
            "trend_id": item.id, "revision": item.revision, "scope": "public", "visible": false
        ])
        let flags = try object(visibility)
        guard flags["ok"] as? Bool == true, flags["trend_id"] as? String == item.id,
              flags["revision"] as? Int == item.revision, flags["scope"] as? String == "public",
              flags["visible"] as? Bool == false else { throw Failure.unconfirmed }
        try await checkManualState(item, stamp: stamp, requireNoImage: true, requirePrivate: true)
        let boundary = "TTActualidad-" + UUID().uuidString
        var form = Data()
        for (name, value) in [("ticket", ticket), ("trend_id", item.id), ("revision", String(item.revision))] {
            form.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"\r\n\r\n\(value)\r\n".utf8))
        }
        form.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"image\"; filename=\"imagen.\(ext)\"\r\nContent-Type: \(mime)\r\n\r\n".utf8))
        form.append(data)
        form.append(Data("\r\n--\(boundary)--\r\n".utf8))
        // A failed response may still represent an uploaded image. Never
        // automatically send a second ticket or retry this revision.
        submitted.insert(key + ":manual")
        let (saved, _) = try await siteExchange("/api/manual-v2-image", upload: form, boundary: boundary)
        let reply = try object(saved)
        guard let row = reply["image"] as? [String: Any] else { throw Failure.unconfirmed }
        let record = try JSONDecoder().decode(V2ManualImageRecord.self,
                       from: JSONSerialization.data(withJSONObject: row))
        guard record.valid, record.key == key, record.sha256 == hash, record.mime == mime else {
            throw Failure.unconfirmed
        }
        let readback = await refreshManualCatalog()
        guard readback[key] == record else { throw Failure.unconfirmed }
        _ = try await readManualAsset(record)
        try await checkManualState(item, stamp: stamp, requirePrivate: true)
    }

    static func loginMessage(_ error: Error) -> String {
        if let failure = error as? Failure {
            switch failure {
            case .loginHTTP(401): return "V2 ha rechazado la contraseña (L401). Comprueba que sea la de la web V2."
            case .loginHTTP(403): return "V2 ha rechazado la solicitud de acceso (L403)."
            case .loginHTTP(429): return "Demasiados intentos (L429). No vuelvas a intentarlo durante al menos un minuto."
            case .loginHTTP(let status): return "El servidor V2 ha respondido con un error HTTP (L\(status))."
            case .loginCookie: return "V2 ha respondido, pero falta una sesión válida (LCOOKIE)."
            case .loginSession: return "Inicio de sesión respondido, pero V2 no confirma la sesión (LSESSION)."
            case .loginRedirect: return "El acceso se redirige a otra página (LREDIRECT). No se sigue la redirección."
            case .loginFormat: return "La respuesta no corresponde a la API de V2 (LFORMAT). Puede haber un filtro de red."
            default: return "No se ha podido verificar la respuesta de V2 (LRESPONSE)."
            }
        }
        if let urlError = error as? URLError {
            switch urlError.code {
            case .secureConnectionFailed, .serverCertificateHasBadDate, .serverCertificateUntrusted,
                 .serverCertificateHasUnknownRoot, .serverCertificateNotYetValid,
                 .clientCertificateRejected, .clientCertificateRequired:
                return "No se puede establecer una conexión segura con V2 (TLS \(urlError.errorCode)). Comprueba el acceso autorizado."
            case .cannotFindHost, .dnsLookupFailed:
                return "No se encuentra el servidor V2 (DNS \(urlError.errorCode))."
            case .timedOut, .cannotConnectToHost, .networkConnectionLost, .notConnectedToInternet:
                return "No se puede conectar con V2 (RED \(urlError.errorCode))."
            default: return "Error de conexión con V2 (RED \(urlError.errorCode))."
            }
        }
        return "No se pudo interpretar la respuesta de V2 (LDECODE)."
    }

    // No password, cookie or mutation. A genuine unauthenticated /api/me
    // responds 401 JSON; this probe does not bypass any access restriction.
    func checkConnection() async {
        guard !busy, !actionBusy, !authenticated,
              let url = URL(string: Self.origin + "/api/me") else { return }
        busy = true
        defer { busy = false }
        connectionCheck = "Comprobando acceso al servidor…"
        do {
            var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
            request.setValue("application/json", forHTTPHeaderField: "Accept")
            request.setValue("no-store", forHTTPHeaderField: "Cache-Control")
            let (data, response) = try await transport(request)
            guard let http = response as? HTTPURLResponse, http.url == url else {
                throw Failure.loginRedirect
            }
            guard !(300...399).contains(http.statusCode) else { throw Failure.loginRedirect }
            guard http.statusCode == 401, http.mimeType?.lowercased() == "application/json",
                  (try? object(data)["error"] as? String) == "unauthorized" else {
                connectionCheck = "Respuesta inesperada del servidor (C\(http.statusCode)). No se han enviado credenciales."
                return
            }
            connectionCheck = "El servidor V2 responde correctamente (C401 esperado). Ya puedes probar el inicio de sesión."
        } catch {
            connectionCheck = Self.loginMessage(error)
        }
    }
}
