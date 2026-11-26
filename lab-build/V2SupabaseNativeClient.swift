import Foundation
#if canImport(Security)
import Security
#endif
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

// Native build 117 migration adapter. No Cloudflare, Netlify, raw GitHub,
// service key, or external publishing fallback. Only laboratory APIs.
@MainActor
final class V2SupabaseNativeClient {
    enum Failure: Error, Equatable { case unauthorized, invalidResponse, staleRanking, refused(Int), unsupported }
    typealias Transport = (URLRequest) async throws -> (Data, URLResponse)
    static let origin = "https://gafyvotjwnzwspacnfap.supabase.co"
    private static let key = "sb_publishable_l-BIFuM0g_JIyztDY1u2vA_YHfT4-Jo"
    private static let endpoint = "/functions/v1/ttactualidad-lab-buttons"
    private static let imageEndpoint = "/functions/v1/ttactualidad-lab-preview"
    private let transport: Transport
    private var accessToken: String?
    private var refreshToken: String?
    private var expiresAt: Date?
    private var refreshTask: Task<Void, Error>?
    struct SessionStore {
        let load: () -> String?
        let save: (String) -> Bool
        let remove: () -> Void
        static var device: Self {
#if canImport(Security)
            let query: [String:Any] = [kSecClass as String:kSecClassGenericPassword,
                kSecAttrService as String:"com.fabricelop.ttactualidad.supabase.session.v1",
                kSecAttrAccount as String:"refresh-token"]
            return .init(load: {
                var q=query; q[kSecReturnData as String]=true; q[kSecMatchLimit as String]=kSecMatchLimitOne
                var result: CFTypeRef?; guard SecItemCopyMatching(q as CFDictionary,&result)==errSecSuccess,
                    let data=result as? Data else { return nil }; return String(data:data,encoding:.utf8)
            }, save: { token in
                let data=Data(token.utf8)
                let update=SecItemUpdate(query as CFDictionary,[kSecValueData as String:data] as CFDictionary)
                if update==errSecSuccess { return true }
                guard update==errSecItemNotFound else { return false }
                var q=query; q[kSecValueData as String]=data
                q[kSecAttrAccessible as String]=kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
                return SecItemAdd(q as CFDictionary,nil)==errSecSuccess
            }, remove: { SecItemDelete(query as CFDictionary) })
#else
            return .init(load:{nil},save:{_ in false},remove:{})
#endif
        }
        static var ephemeral: Self { .init(load:{nil},save:{_ in true},remove:{}) }
    }
    private let store: SessionStore
    private(set) var sessionSaved = false
    private var generation = UUID()
    private struct Episode { let revision: Int; let stamp: String }
    private var episodes: [String: Episode] = [:]
    private var rankingAt: Date?
    private var snapshotSHA: String?
    private final class NoRedirect: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask,
                        willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest,
                        completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
    }
    init(transport: Transport? = nil, store: SessionStore? = nil) {
        self.store = store ?? (transport == nil ? .device : .ephemeral)
        if let transport { self.transport = transport }
        else {
            let config = URLSessionConfiguration.ephemeral
            config.urlCache = nil; config.httpCookieStorage = nil; config.httpShouldSetCookies = false
            config.timeoutIntervalForRequest = 15; config.timeoutIntervalForResource = 25
            let session = URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
            self.transport = { try await session.data(for: $0) }
        }
    }
    var authenticated: Bool { accessToken != nil }
    func clear() {
        generation=UUID();refreshTask?.cancel();refreshTask=nil;accessToken=nil;refreshToken=nil;expiresAt=nil
        episodes.removeAll();rankingAt=nil;snapshotSHA=nil;sessionSaved=false
    }
    private static func validRefresh(_ token: String) -> Bool {
        (1...8192).contains(token.utf8.count) && token.utf8.allSatisfy{ (33...126).contains($0) }
    }
    private func acceptSession(_ data: Data) throws {
        let p=try Self.json(data)
        guard let token=p["access_token"] as? String,token.count<=8192,
              token.range(of:#"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$"#,options:.regularExpression) != nil,
              let refresh=p["refresh_token"] as? String,Self.validRefresh(refresh),
              let seconds=p["expires_in"] as? Int,(1...86400).contains(seconds) else { throw Failure.invalidResponse }
        accessToken=token;refreshToken=refresh;expiresAt=Date().addingTimeInterval(TimeInterval(seconds))
        sessionSaved=store.save(refresh)
    }
    private func ensureAccess() async throws {
        if let accessToken, !accessToken.isEmpty, let expiresAt, expiresAt.timeIntervalSinceNow>90 { return }
        if let task=refreshTask { try await task.value;return }
        guard let token=refreshToken ?? store.load(),Self.validRefresh(token) else { throw Failure.unauthorized }
        let current=generation
        let task=Task { @MainActor in
            do {
                let (data,_)=try await self.send("/auth/v1/token?grant_type=refresh_token",["refresh_token":token],needsToken:false)
                guard current==self.generation,!Task.isCancelled else {throw Failure.unauthorized}
                try self.acceptSession(data)
            } catch {
                if current==self.generation {
                    if let failure=error as? Failure, failure == .unauthorized || failure == .refused(400) { self.store.remove() }
                    self.accessToken=nil;self.refreshToken=nil;self.expiresAt=nil
                }
                throw error
            }
        }
        refreshTask=task
        defer { if current==generation {refreshTask=nil} }
        try await task.value
    }
    func restore() async throws -> Bool {
        guard let token=store.load(),Self.validRefresh(token) else {return false}
        clear();refreshToken=token
        do {try await ensureAccess();_ = try await ranking();return true}
        catch {clear();throw error}
    }
    private static func date(_ value: String?) -> Date? {
        guard let value else { return nil }
        let parser = ISO8601DateFormatter(); parser.formatOptions = [.withInternetDateTime,.withFractionalSeconds]
        if let d = parser.date(from:value) { return d }
        parser.formatOptions = [.withInternetDateTime]; return parser.date(from:value)
    }
    private static func validTrend(_ id: String) -> Bool { id.range(of: #"^trv2-[a-f0-9]{24}$"#, options:.regularExpression) != nil }
    private static func validNews(_ id: String) -> Bool { id.range(of: #"^ttn2-[a-f0-9]{24}$"#, options:.regularExpression) != nil }
    private static func uuid4(_ id: String) -> Bool { id.range(of: #"^[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-4[a-fA-F0-9]{3}-[89aAbB][a-fA-F0-9]{3}-[a-fA-F0-9]{12}$"#, options:.regularExpression) != nil }
    private static func json(_ data: Data) throws -> [String:Any] {
        guard let o = try JSONSerialization.jsonObject(with:data) as? [String:Any] else { throw Failure.invalidResponse }; return o
    }
    private func send(_ path: String, _ body: [String:Any], needsToken: Bool = true, image: Bool = false) async throws -> (Data,HTTPURLResponse) {
        // Fixed allowlist; never forward a bearer to an arbitrary host/path.
        guard [Self.endpoint,Self.imageEndpoint,"/auth/v1/token?grant_type=password","/auth/v1/token?grant_type=refresh_token","/auth/v1/logout?scope=local"].contains(path),
              !image || (path == Self.imageEndpoint && needsToken),
              let url = URL(string:Self.origin+path) else { throw Failure.unsupported }
        if needsToken { try await ensureAccess() }
        let current = generation
        var req = URLRequest(url:url,cachePolicy:.reloadIgnoringLocalCacheData,timeoutInterval:15)
        req.httpMethod = "POST"; req.setValue(Self.key,forHTTPHeaderField:"apikey")
        if needsToken, let accessToken { req.setValue("Bearer "+accessToken,forHTTPHeaderField:"Authorization") }
        req.setValue("application/json",forHTTPHeaderField:"Content-Type")
        req.setValue(image ? "image/png, image/jpeg, image/webp" : "application/json",forHTTPHeaderField:"Accept")
        req.setValue("no-store",forHTTPHeaderField:"Cache-Control")
        req.httpBody = try JSONSerialization.data(withJSONObject:body)
        let (data,response) = try await transport(req)
        guard current == generation, let http = response as? HTTPURLResponse, http.url == url else { throw Failure.invalidResponse }
        if [401,403].contains(http.statusCode) { if needsToken { clear() }; throw Failure.unauthorized }
        if path.hasPrefix("/auth/v1/logout"), (200...299).contains(http.statusCode) { return (data,http) }
        guard http.statusCode == 200 || http.statusCode == 202 else { throw Failure.refused(http.statusCode) }
        if image {
            guard ["image/png","image/jpeg","image/webp"].contains(http.mimeType?.lowercased() ?? ""),
                  (100_000...8_388_608).contains(data.count),
                  let etag = http.value(forHTTPHeaderField:"ETag"),
                  etag.range(of:#"^"[a-f0-9]{64}"$"#,options:.regularExpression) != nil else { throw Failure.invalidResponse }
        } else {
            guard http.mimeType?.lowercased() == "application/json", !data.isEmpty, data.count <= 2_000_000 else { throw Failure.invalidResponse }
        }
        return (data,http)
    }
    func login(email: String, password: String) async throws {
        clear();store.remove()
        guard email.count <= 254, email.contains("@"), !password.isEmpty, password.utf16.count <= 256 else { throw Failure.unauthorized }
        do {
            let (data,_) = try await send("/auth/v1/token?grant_type=password",["email":email,"password":password],needsToken:false)
            try acceptSession(data)
            _ = try await ranking()
        } catch { clear();store.remove();throw error }
    }
    func logout() async {
        if authenticated { _ = try? await send("/auth/v1/logout?scope=local",[:]) }
        store.remove();clear()
    }
    private func api(_ body:[String:Any]) async throws -> (Data,HTTPURLResponse) { try await send(Self.endpoint,body) }
    private func checkedRanking(_ data: Data) throws {
        let root = try Self.json(data)
        guard root["mode"] as? String == "lab_persistent", root["effects_enabled"] as? Bool == false,
              root["project"] as? String == "ttactualidad-v2",root["country"] as? String == "ES",root["count"] as? Int == 30,
              let rows = root["items"] as? [[String:Any]],rows.count == 30,
              let sha=root["snapshot_sha"] as? String,sha.range(of:#"^[a-f0-9]{40}$"#,options:.regularExpression) != nil,
              let stamp = Self.date(root["captured_at"] as? String),(-30...2700).contains(Date().timeIntervalSince(stamp)) else { throw Failure.staleRanking }
        var next:[String:Episode]=[:];var ranks=Set<Int>()
        for row in rows {
            guard let id=row["trend_id"] as? String,Self.validTrend(id),next[id]==nil,
                  let rev=row["revision"] as? Int,(1...100000).contains(rev),let rank=row["rank"] as? Int,(1...30).contains(rank),ranks.insert(rank).inserted,
                  let entry=row["entered_top30_at"] as? String,let d=Self.date(entry),d<=stamp else { throw Failure.staleRanking }
            next[id]=Episode(revision:rev,stamp:entry)
        }
        episodes=next;rankingAt=Date();snapshotSHA=sha
    }
    private func ranking() async throws -> (Data,HTTPURLResponse) {
        episodes.removeAll(); rankingAt=nil; snapshotSHA=nil
        let result=try await api(["op":"native_ranking"]);try checkedRanking(result.0);return result
    }
    private func episode(_ body:[String:Any]) throws -> [String:Any] {
        guard let id=body["trend_id"] as? String,Self.validTrend(id),let e=episodes[id],let rankingAt,Date().timeIntervalSince(rankingAt)<=120 else { throw Failure.staleRanking }
        if let revision=body["revision"] { guard revision as? Int == e.revision else { throw Failure.staleRanking } }
        if let entry=body["entered_top30_at"] { guard let entry=entry as? String,Self.date(entry)==Self.date(e.stamp) else { throw Failure.staleRanking } }
        return ["trend_id":id,"revision":e.revision,"entered_top30_at":e.stamp]
    }
    private func write(_ op:String,_ body:[String:Any],id:String=UUID().uuidString.lowercased()) async throws -> ([String:Any],HTTPURLResponse) {
        guard Self.uuid4(id) else { throw Failure.invalidResponse }
        let (data,http)=try await api(["op":"action","action":op,"request_id":id,"body":body])
        let r=try Self.json(data)
        guard r["ok"] as? Bool == true,r["mode"] as? String == "lab_persistent",r["effects_enabled"] as? Bool == false,r["publication_sent"] as? Bool == false,
              (r["request_id"] as? String)?.lowercased()==id.lowercased() else { throw Failure.invalidResponse }
        return (r,http)
    }
    func forceRadar(requestID: UUID, start: Bool) async throws -> String {
        let id = requestID.uuidString.lowercased()
        let (data, _) = try await api(["op":"native_force_radar","request_id":id,"start":start])
        let root = try Self.json(data)
        guard root["ok"] as? Bool == true, let state = root["state"] as? String,
              ["queued","busy","imported","unchanged","not_modified","already_checked","rate_limited","budget_stop","failed","expired"].contains(state) else { throw Failure.invalidResponse }
        if ["queued","imported","unchanged","not_modified","already_checked","failed","expired"].contains(state) {
            guard root["request_id"] as? String == id else { throw Failure.invalidResponse }
        }
        return state
    }

    func bulletin(selection: [String:Int], requestID: UUID) async throws -> String {
        guard authenticated,let snapshotSHA,let rankingAt,Date().timeIntervalSince(rankingAt)<=120,
              (1...30).contains(selection.count), selection.allSatisfy({episodes[$0.key]?.revision==$0.value}) else {throw Failure.staleRanking}
        let id=requestID.uuidString.lowercased()
        let rows:[[String:Any]]=selection.keys.sorted().map{["trend_id":$0,"revision":selection[$0]!]}
        let (data,_)=try await api(["op":"native_bol","request_id":id,"snapshot_sha":snapshotSHA,"selection":rows])
        let r=try Self.json(data)
        guard r["ok"] as? Bool==true,r["mode"] as? String=="lab_persistent",r["effects_enabled"] as? Bool==false,r["worker_started"] as? Bool==false,r["publication_sent"] as? Bool==false,
              (r["request_id"] as? String)?.lowercased()==id,let state=r["state"] as? String,["queued","leased","done","incident","superseded"].contains(state) else {throw Failure.invalidResponse}
        return state
    }
    func trendImage(path:String) async throws -> (Data,HTTPURLResponse) {
        guard let parts=URLComponents(string:path),parts.host==nil,parts.scheme==nil,
              parts.path.hasPrefix("/api/image/"),parts.queryItems?.count==1,
              let revision=Int(parts.queryItems?.first(where:{$0.name=="revision"})?.value ?? "") else { throw Failure.unsupported }
        let id=String(parts.path.dropFirst("/api/image/".count))
        let e=try episode(["trend_id":id,"revision":revision])
        let result=try await send(Self.imageEndpoint,["op":"image","trend_id":id,"revision":revision],image:true)
        _=try episode(e)
        return result
    }
    func newsImage(eventID: String, verifiedAt: String) async throws -> (Data,HTTPURLResponse) {
        guard Self.validNews(eventID), verifiedAt.count<=64, Self.date(verifiedAt) != nil else { throw Failure.invalidResponse }
        return try await send(Self.imageEndpoint,["op":"news_image","event_id":eventID,"verified_at":verifiedAt],image:true)
    }
    private func checkedMarks(_ data: Data) throws {
        let root=try Self.json(data)
        guard root["ok"] as? Bool == true,root["mode"] as? String == "lab_persistent",root["effects_enabled"] as? Bool == false,
              let complete=root["complete"] as? Bool,let unknown=root["unknown_count"] as? Int,(0...30).contains(unknown),
              let known=root["known_entries"] as? [String:String],known.count+unknown==30,complete==(unknown==0),
              let marked=root["marks"] as? [String:String],let captured=Self.date(root["captured_at"] as? String),
              (-30...120).contains(Date().timeIntervalSince(captured)),
              known.allSatisfy({ id,stamp in episodes[id].flatMap{Self.date($0.stamp)} == Self.date(stamp) && episodes[id] != nil }),
              marked.allSatisfy({ id,stamp in guard let entered=Self.date(known[id]),let mark=Self.date(stamp) else{return false};return mark>=entered && mark<=captured }) else { throw Failure.staleRanking }
    }
    // Maps the actual build-117 V2OriginalSession methods to the isolated
    // API. Unsupported routes fail closed. HTTP response still belongs to
    // Supabase; the caller must never treat it as a Cloudflare cookie login.
    func exchange(_ path:String,body:[String:Any]?=nil,requestID:String?=nil) async throws -> (Data,HTTPURLResponse) {
        guard authenticated else { throw Failure.unauthorized }
        let operationID=requestID ?? UUID().uuidString.lowercased()
        if body==nil {
            switch path {
            case "/api/state/web-top30.json": return try await ranking()
            case "/api/marks":
                let result=try await api(["op":"native_marks_partial"])
                try checkedMarks(result.0);return result
            case "/api/publication-count": return try await api(["op":"native_publications","news":false])
            case "/api/news-master-publications": return try await api(["op":"native_publications","news":true])
            default:
                guard let parts=URLComponents(string:path),parts.path=="/api/news-master",parts.host==nil,parts.scheme==nil else { throw Failure.unsupported }
                let q=parts.queryItems?.first(where:{$0.name=="q"})?.value ?? ""
                let page=Int(parts.queryItems?.first(where:{$0.name=="page"})?.value ?? "1") ?? 1
                guard q.count<=120,(1...10000).contains(page) else { throw Failure.invalidResponse }
                return try await api(["op":"native_news_images","page":page,"query":q])
            }
        }
        guard let body else { throw Failure.invalidResponse }
        var op:String;var payload:[String:Any];var id=operationID
        switch path {
        case "/api/marks":
            op="trend_mark";payload=try episode(body);guard let marked=body["marked"] as? Bool else { throw Failure.invalidResponse };payload["marked"]=marked
        case "/api/publication-count":
            op="trend_pu";payload=try episode(body);guard let event=body["event_id"] as? String,Self.uuid4(event) else { throw Failure.invalidResponse };id=event
        case "/api/re-explain","/api/incident-rex":
            payload=try episode(body);op=path.hasSuffix("incident-rex") ? "incident_rex" : ((body["mode"] as? String)=="x" ? "re_x":"rei_t")
            if op != "rei_t" { guard let hints=body["hints"] as? String,(10...1200).contains(hints.trimmingCharacters(in:.whitespacesAndNewlines).count) else { throw Failure.invalidResponse };payload["hints"]=hints }
        case "/api/trend-image-retry": op="rei_ia";payload=try episode(body)
        case "/api/image-visibility":
            payload=try episode(body)
            if body["scope"] as? String == "public",let value=body["visible"] as? Bool { op="trend_image_public";payload["value"]=value }
            else if body["scope"] as? String == "both",let value=body["hidden"] as? Bool { op="trend_image_hidden";payload["value"]=value }
            else { throw Failure.invalidResponse }
        case "/api/news-master-action":
            guard let eid=body["id"] as? String,Self.validNews(eid),let action=body["action"] as? String else { throw Failure.invalidResponse }
            payload=["event_id":eid]
            switch action {case "red":op="news_mark";guard let value=body["value"] as? Bool else { throw Failure.invalidResponse };payload["marked"]=value
            case "published":op="news_pu"
            case "suppress":op="news_suppress"
            default:throw Failure.unsupported}
        default:throw Failure.unsupported
        }
        var (reply,http)=try await write(op,payload,id:id)
        if op.hasPrefix("news_") { guard reply["id"] as? String==payload["event_id"] as? String else { throw Failure.invalidResponse };reply["action"]=body["action"] }
        else { guard reply["trend_id"] as? String==payload["trend_id"] as? String,reply["revision"] as? Int==payload["revision"] as? Int else { throw Failure.invalidResponse } }
        switch op {
        case "trend_mark":reply["marked"]=reply["marked_red"];if reply["marked_red"] as? Bool==false {reply["marked_at"]=NSNull()}
        case "trend_pu":
            let (data,_)=try await api(["op":"native_publications","news":false]);let p=try Self.json(data)
            guard let events=p["events"] as? [[String:Any]],events.contains(where:{($0["event_id"] as? String)?.lowercased()==id.lowercased() && $0["trend_id"] as? String==payload["trend_id"] as? String && $0["revision"] as? Int==payload["revision"] as? Int}) else {throw Failure.invalidResponse}
            reply["events"]=events;reply["count"]=p["count"];reply["window_hours"]=24
        case "re_x","incident_rex","rei_t":reply["base_revision"]=reply["revision"];reply["mode"]=op=="re_x" ? "x":"standard"
        case "trend_image_public":reply["scope"]="public";reply["visible"]=reply["public_image_visible"]
        case "trend_image_hidden":reply["scope"]="both";reply["hidden"]=reply["image_suppressed"]
        default:break
        }
        return (try JSONSerialization.data(withJSONObject:reply),http)
    }
}
