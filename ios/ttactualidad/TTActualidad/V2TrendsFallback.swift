import Foundation
import SwiftUI
import UIKit

// GitHub fallback is read-only. The explicitly authenticated original session
// is separate; private ranking and marks are never written to the fallback cache.
struct V2TrendRecord: Identifiable {
    let id: String
    let revision: Int
    let rank: Int
    let name: String
    let status: String
    let statusLabel: String
    let explanation: String
    let explainedAt: Date?
    let enteredAt: Date?
    let imageAvailable: Bool
    let imageURL: URL?
    let chatURL: URL?
    let movement: String
    let positionsChanged: Int
    let previousRank: Int?
    let causeStatus: String?
    let editorialStatus: String?
    let publicImageVisible: Bool?
    let imageSuppressed: Bool
    let reInProgress: Bool
    let imageIncident: Bool
    let imageInProgress: Bool
    let manualImage: V2ManualImageRecord?

    var isExplained: Bool { !explanation.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    var isWorking: Bool { ["en_elaboracion", "in_progress"].contains(status) }
}

enum V2TrendFeed {
    static let branch = "feature/ttactualidad-v2-clean"
    static let base = "https://raw.githubusercontent.com/fabricelop/europapress-rss/" + branch + "/"
    static let top30Path = "v2/ttendencias/state/web-top30.json"
    static let queuePath = "v2/ttendencias/state/editorial-queue.json"

    struct ImageEntry: Codable {
        let revision: Int
        let path: String
    }

    static func date(_ string: String?) -> Date? {
        guard let string, !string.isEmpty else { return nil }
        let parser = ISO8601DateFormatter()
        parser.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let value = parser.date(from: string) { return value }
        parser.formatOptions = [.withInternetDateTime]
        return parser.date(from: string)
    }

    static func validID(_ id: String) -> Bool {
        id.range(of: #"^trv2-[0-9a-f]{24}$"#, options: .regularExpression) != nil
    }

    static func imageURL(for id: String, revision: Int, entry: ImageEntry?) -> URL? {
        guard validID(id), revision >= 1, let entry, entry.revision == revision else { return nil }
        let prefix = "v2/ttendencias/generated-images/"
        let path = entry.path
        let legacy = path.hasPrefix(prefix + id + "-r" + String(revision) + "-") &&
            [".png", ".jpg", ".webp"].contains(where: { path.hasSuffix($0) })
        let stable = path == prefix + id + ".image"
        guard (legacy || stable), !path.contains(".."),
              !path.contains("?"), !path.contains("#"), !path.contains("%") else { return nil }
        return URL(string: base + path)
    }

    static func imageEntries(_ data: Data) throws -> [String: ImageEntry] {
        guard let root = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              root["step"] as? String == "04_editorial_queue",
              let items = root["items"] as? [String: [String: Any]] else {
            throw FeedError.invalid
        }
        var entries: [String: ImageEntry] = [:]
        for (id, row) in items where validID(id) {
            guard let revision = row["revision"] as? Int,
                  let capture = row["capture"] as? [String: Any],
                  let image = capture["image"] as? [String: Any],
                  let imageRevision = image["revision"] as? Int,
                  imageRevision == revision,
                  let path = image["path"] as? String else { continue }
            let entry = ImageEntry(revision: revision, path: path)
            if imageURL(for: id, revision: revision, entry: entry) != nil {
                entries[id] = entry
            }
        }
        return entries
    }

    static func decode(_ data: Data, images: [String: ImageEntry], manual: [String: V2ManualImageRecord] = [:]) throws -> ([V2TrendRecord], Date?) {
        guard let root = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let raw = root["items"] as? [[String: Any]],
              raw.count <= 30 else { throw FeedError.invalid }
        var seen = Set<String>()
        let entries: [V2TrendRecord] = raw.compactMap { row in
            guard let id = row["trend_id"] as? String, validID(id), seen.insert(id).inserted,
                  let rank = row["rank"] as? Int, (1...30).contains(rank),
                  let revision = row["revision"] as? Int, revision >= 1,
                  let name = row["name"] as? String, !name.isEmpty else { return nil }
            let manualImage = manual[id + ":" + String(revision)]
            let privateFlagsVerified = row["public_image_visible"] as? Bool != nil
            let manualReady = privateFlagsVerified && row["status"] as? String == "explicada" &&
                row["image_suppressed"] as? Bool != true && row["re_in_progress"] as? Bool != true &&
                manualImage?.valid == true
            let imageAvailable = row["image_available"] as? Bool == true || manualReady
            let chat = URL(string: row["chat_url"] as? String ?? "")
            let safeChat = chat?.scheme == "https" && chat?.host == "chatgpt.com" ? chat : nil
            return V2TrendRecord(
                id: id, revision: revision, rank: rank, name: name,
                status: row["status"] as? String ?? "desconocido",
                statusLabel: row["status_label"] as? String ?? "Estado desconocido",
                explanation: row["explanation"] as? String ?? "",
                explainedAt: date(row["captured_at"] as? String),
                enteredAt: date(row["entered_top30_at"] as? String),
                imageAvailable: imageAvailable,
                imageURL: imageAvailable ? imageURL(for: id, revision: revision, entry: images[id]) : nil,
                chatURL: safeChat,
                movement: row["movement"] as? String ?? "",
                positionsChanged: row["positions_changed"] as? Int ?? 0,
                previousRank: row["previous_rank"] as? Int,
                causeStatus: row["cause_status"] as? String,
                editorialStatus: row["editorial_status"] as? String,
                publicImageVisible: row["public_image_visible"] as? Bool,
                imageSuppressed: row["image_suppressed"] as? Bool == true,
                reInProgress: row["re_in_progress"] as? Bool == true,
                imageIncident: row["image_incident_available"] as? Bool == true,
                imageInProgress: row["image_in_progress"] as? Bool == true,
                manualImage: manualReady ? manualImage : nil
            )
        }
        guard entries.count == raw.count else { throw FeedError.invalid }
        return (entries.sorted { $0.rank < $1.rank }, date(root["captured_at"] as? String))
    }

    enum FeedError: Error { case invalid, http }
}

// V2's explanation is a full editorial dossier. Only the short post inside
// its editorial section is suitable for X; never publish source notes or the
// "N caracteres / Sin hashtags" metadata as the public caption.
enum V2TrendXDraft {
    static func editorialText(from dossier: String) -> String? {
        let lines = dossier.components(separatedBy: .newlines)
        func clean(_ line: String) -> String {
            line.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        if let opening = lines.firstIndex(where: {
            clean($0).hasPrefix(":::writing{") && $0.contains("social_post")
        }), let closing = lines.indices.first(where: {
            $0 > opening && clean(lines[$0]) == ":::"
        }) {
            return nonempty(lines[(opening + 1)..<closing].joined(separator: "\n"))
        }

        // Older V2 editorial captures used "Writing" under a heading rather
        // than the :::writing social_post block. The first paragraph is the
        // editorial caption; the later paragraphs are context and evidence.
        let headings = ["explicación principal", "texto para x",
                        "texto propuesto para listas", "explicación para listas"]
        let heading = lines.firstIndex(where: { line in
            headings.contains { clean(line).lowercased().hasPrefix($0) }
        })
        let writing = lines.firstIndex(where: { clean($0) == "Writing" })
        guard let anchor = heading ?? writing else { return nil }
        var cursor = anchor + 1
        while cursor < lines.count &&
            (clean(lines[cursor]).isEmpty || clean(lines[cursor]) == "Writing") {
            cursor += 1
        }
        guard cursor < lines.count else { return nil }
        var paragraph: [String] = []
        while cursor < lines.count && !clean(lines[cursor]).isEmpty {
            let line = clean(lines[cursor])
            guard !line.hasPrefix(":::") && !line.hasPrefix("ESTADO_") else { break }
            paragraph.append(line)
            cursor += 1
        }
        return nonempty(paragraph.joined(separator: "\n"))
    }

    static func permalink(for trendID: String) -> String? {
        guard V2TrendFeed.validID(trendID) else { return nil }
        return "https://ttactualidad.rainyraven22.chatgpt.site/tendencias/" + trendID
    }

    static func post(from dossier: String, trendID: String) -> String? {
        guard let editorial = editorialText(from: dossier),
              let permanentURL = permalink(for: trendID) else { return nil }
        return TTActualidadXPost.payload(editorial: editorial, news: false, permanentURL: permanentURL)
    }

    private static func nonempty(_ value: String) -> String? {
        let clean = value.trimmingCharacters(in: .whitespacesAndNewlines)
        return clean.isEmpty ? nil : clean
    }
}

// This is an authenticated GitHub issue-comment TRANSPORT, not permission to
// rewrite V2's queue or its explanation from a mobile chat. GitHub Actions
// rechecks revision and runs V2's native REI-T reset; Windows then investigates
// the new revision and persists the explanation and image as usual.
enum V2MobileRePrompt {
    static func build(_ item: V2TrendRecord) -> String {
        """
        TT_ACTUALIDAD_V2_REI_T_GITHUB_V1 | ORDEN OPERATIVA: ejecuta para «\(item.name)» el mismo reinicio REI-T que el botón de TTActualidad V2. NO basta con investigar, redactar una ficha o decir que Cloudflare es inaccesible: debes activar y verificar la operación en GitHub.

        Repositorio EXCLUSIVO: fabricelop/europapress-rss. Rama de datos EXCLUSIVA: feature/ttactualidad-v2-clean.
        Identificador V2 EXACTO: \(item.id). Revisión base EXACTA: \(item.revision). Posición informativa del móvil: \(item.rank).

        El botón REI-T de V2 es asíncrono: reinicia y prioriza una revisión; el elaborador V2 investiga desde cero y genera después explicación e imagen nuevas. Este chat debe causar ESE reinicio real a través de GitHub (sin solicitar acceso a Cloudflare ni usar el PC como transporte), no simular el resultado editorial.

        1. Usa el conector GitHub. Relee en la rama indicada v2/ttendencias/state/web-top30.json, editorial-queue.json e history.json. Confirma que este ID aparece UNA SOLA VEZ en el Top 30 y que tanto la cola como el Top 30 siguen en revisión \(item.revision). Si no coincide, DETENTE y explica la revisión actual. No uses ningún archivo trends/ de main ni la cola de V1.
        2. Revisa los comentarios del issue EXCLUSIVO #538 del repositorio: si ya hay una solicitud de fabricelop para ESTE identificador y ESTA revisión, no la dupliques. Comprueba su recibo vinculado y el estado canónico; si sigue pendiente, indícalo y espera o consulta el workflow, sin publicar otra solicitud.
        3. Si no hay solicitud previa, escribe UN SOLO comentario nuevo como fabricelop en ese issue, con este cuerpo exacto y ninguna otra línea:
        TT_V2_MOBILE_RE_REQUEST_V1
        {"trend_id":"\(item.id)","base_revision":\(item.revision),"intent":"rei-t"}
        No edites directamente la cola, el historial, el Top 30, la rama main, las decisiones privadas, Noticias ni V1. No reutilices los PR de control #2/#7. El aplicador oficial debe reiniciar la revisión a \(item.revision + 1), conservar el antecedente y priorizar investigación e imagen nuevas.
        4. Conserva el enlace e ID del comentario de solicitud (nuevo o previo). El workflow oficial «TTActualidad V2 - aplicar REI-T manual del iPhone sin Cloudflare» publicará en el mismo issue un recibo TT_V2_MOBILE_RE_RECEIPT_V1 con source_comment_id igual al de esa solicitud. Lee el recibo, comprueba state=APPLIED o ALREADY_APPLIED y relee en la rama V2 la cola y web-top30 para verificar la nueva revisión. Si aún no hay recibo, consulta el workflow y no proclames éxito.
        5. Termina con un resultado inequívoco: «REI-T APLICADO EN V2» únicamente con recibo válido y nueva revisión comprobada, indicando ID, revisión anterior→nueva y enlaces de solicitud/recibo; en otro caso «REI-T NO APLICADO» o «PENDIENTE DE RECIBO», con motivo. No presentes un texto investigado en este chat como si estuviera persistido. No publiques en X ni invoques ImageGen manualmente.
        6. Distingue «REI-T aplicado en GitHub» de «explicación e imagen nuevas terminadas»: estas últimas solo se confirman cuando el elaborador V2 las haya persistido. La marca roja privada de D1 no se cambia con esta vía sin Cloudflare; no afirmes equivalencia en ese detalle.

        Si el conector GitHub no está disponible, falta autorización, aparece un conflicto de revisión o falla la comprobación, informa del bloqueo sin inventar acciones. NO sustituyas el REI-T por una investigación ni una petición genérica de actualización en Cloudflare.
        """
    }
}

// Only an explicitly approved, authenticated integration may implement this
// interface. No public GitHub feed, local defaults, proxy or admin token.
@MainActor
protocol V2SharedMarksProvider {
    func read() async throws -> V2SharedMarkPolicy.Snapshot
    func set(_ request: V2SharedMarkPolicy.Request) async throws -> V2SharedMarkPolicy.Receipt
}

@MainActor
final class V2TrendsFallbackStore: ObservableObject {
    @Published private(set) var items: [V2TrendRecord] = []
    @Published private(set) var radarAt: Date?
    @Published private(set) var checkedAt: Date?
    @Published private(set) var isLoading = false
    @Published private(set) var isCached = true
    @Published private(set) var notice = "Cargando Top 30 de V2 desde GitHub…"
    @Published private(set) var sharedMarks: V2SharedMarkPolicy.Snapshot?
    @Published private(set) var markPending = false
    @Published private(set) var markNotice = "R compartida: conexión autorizada pendiente."
    private let marksProvider: (any V2SharedMarksProvider)?
    let original: V2OriginalSession?
    @Published private(set) var hasOriginalRanking = false
    private var marksReading = false
    private var markGeneration = 0

    var canReadSharedMarks: Bool {
        if let original { return original.authenticated && hasOriginalRanking && !isLoading }
        return marksProvider != nil
    }

    private func episode(_ item: V2TrendRecord) -> V2SharedMarkPolicy.Episode {
        .init(id: item.id, rank: item.rank, enteredAt: item.enteredAt)
    }

    func markState(_ item: V2TrendRecord, now: Date) -> V2SharedMarkPolicy.Mark {
        guard !isCached, canReadSharedMarks else { return .unknown }
        return V2SharedMarkPolicy.state(for: episode(item), snapshot: sharedMarks, now: now)
    }

    func unreviewedCount(now: Date) -> Int? {
        guard !isCached, canReadSharedMarks else { return nil }
        return V2SharedMarkPolicy.remaining(items.map { episode($0) }, snapshot: sharedMarks, now: now)
    }

    func refreshSharedMarks() async {
        guard let marksProvider, canReadSharedMarks, !marksReading, !markPending else { return }
        marksReading = true
        let generation = markGeneration
        defer { marksReading = false }
        do {
            let snapshot = try await marksProvider.read()
            guard generation == markGeneration else { return }
            guard snapshot.complete, Date().timeIntervalSince(snapshot.capturedAt) >= -30,
                  Date().timeIntervalSince(snapshot.capturedAt) <= 120 else {
                sharedMarks = nil
                markNotice = "R compartida: respuesta incompleta o caducada."
                return
            }
            sharedMarks = snapshot
            markNotice = "R compartida: estado confirmado."
        } catch {
            guard generation == markGeneration else { return }
            sharedMarks = nil
            markNotice = "No se pudo verificar R compartida."
        }
    }

    func toggleSharedMark(_ item: V2TrendRecord) async {
        guard let marksProvider, canReadSharedMarks, !markPending, !marksReading, !isCached,
              let enteredAt = item.enteredAt,
              let current = items.first(where: { $0.id == item.id && $0.enteredAt == enteredAt }) else { return }
        let state = markState(current, now: Date())
        guard state != .unknown else { return }
        let request = V2SharedMarkPolicy.Request(operationID: UUID(), trendID: item.id,
                                                  enteredAt: enteredAt, marked: state == .unmarked)
        markPending = true
        markGeneration += 1
        sharedMarks = nil
        markNotice = "R: esperando confirmación de V2…"
        defer { markPending = false }
        do {
            let receipt = try await marksProvider.set(request)
            guard let confirmed = items.first(where: { $0.id == request.trendID && $0.enteredAt == request.enteredAt }),
                  V2SharedMarkPolicy.confirms(receipt, request: request, episode: episode(confirmed), now: Date()) else {
                markNotice = "R: resultado no confirmado. Actualiza antes de reintentar."
                return
            }
            sharedMarks = receipt.snapshot
            markNotice = request.marked ? "R guardada en V2." : "R retirada de V2."
        } catch {
            markNotice = "R: resultado no confirmado. Actualiza antes de reintentar."
        }
    }

    private var imageIndex: [String: V2TrendFeed.ImageEntry] = [:]
    private let cacheRoot = FileManager.default.urls(for: .cachesDirectory,
                                                     in: .userDomainMask)[0]
        .appendingPathComponent("TTActualidadV2Fallback", isDirectory: true)

    init(marksProvider: (any V2SharedMarksProvider)? = nil, original: V2OriginalSession? = nil) {
        self.original = original
        self.marksProvider = marksProvider ?? original
        if let data = try? Data(contentsOf: cacheRoot.appendingPathComponent("images.json")),
           let decoded = try? JSONDecoder().decode([String: V2TrendFeed.ImageEntry].self, from: data) {
            imageIndex = decoded
        }
        if let data = try? Data(contentsOf: cacheRoot.appendingPathComponent("top30.json")),
           let parsed = try? V2TrendFeed.decode(data, images: imageIndex) {
            items = parsed.0
            radarAt = parsed.1
            notice = "Mostrando la última copia guardada; pulsa actualizar."
        }
    }

    func refreshIfStale(interval: TimeInterval = 180) async {
        if checkedAt.map({ Date().timeIntervalSince($0) < interval }) == true { return }
        await refresh()
    }

    func invalidateOriginal() {
        guard hasOriginalRanking else { return }
        hasOriginalRanking = false
        sharedMarks = nil
        markGeneration += 1
        items = []
        radarAt = nil
        checkedAt = nil
        isCached = true
        notice = "Sesión privada no disponible. Actualiza para cargar el respaldo."
    }

    func refresh() async {
        guard !isLoading, !markPending, !marksReading else { return }
        isLoading = true
        defer { isLoading = false }
        if let original, original.authenticated {
            do {
                let top = try await original.ranking()
                let catalog = await original.refreshManualCatalog()
                let parsed = try V2TrendFeed.decode(top, images: [:], manual: catalog)
                guard original.authenticated, parsed.0.count == 30 else { throw V2TrendFeed.FeedError.invalid }
                items = parsed.0
                radarAt = parsed.1
                checkedAt = Date()
                isCached = false
                hasOriginalRanking = true
                sharedMarks = nil
                markNotice = "Comprobando R compartida…"
                notice = "Top 30 oficial de V2."
                return
            } catch {
                invalidateOriginal()
                markNotice = "R privada no disponible."
            }
        } else {
            invalidateOriginal()
        }
        let nonce = String(Int(Date().timeIntervalSince1970))
        do {
            // A failed large image ledger must never hide a valid, fresh Top 30.
            async let topRequest = Self.download(V2TrendFeed.top30Path, nonce: nonce)
            async let imageRequest = Self.download(V2TrendFeed.queuePath, nonce: nonce)
            let top = try await topRequest
            let imageData = try? await imageRequest
            var nextImages = imageIndex
            var imagesFresh = false
            if let imageData, let mapped = try? V2TrendFeed.imageEntries(imageData) {
                nextImages = mapped
                imagesFresh = true
            }
            let parsed = try V2TrendFeed.decode(top, images: nextImages)
            imageIndex = nextImages
            items = parsed.0
            radarAt = parsed.1
            checkedAt = Date()
            isCached = false
            notice = imagesFresh ? "V2 actualizado desde GitHub · sin Cloudflare" :
                "Top 30 de V2 actualizado; algunas imágenes no se pudieron verificar."
            try? FileManager.default.createDirectory(at: cacheRoot,
                                                     withIntermediateDirectories: true)
            try? top.write(to: cacheRoot.appendingPathComponent("top30.json"), options: .atomic)
            if imagesFresh, let encoded = try? JSONEncoder().encode(nextImages) {
                try? encoded.write(to: cacheRoot.appendingPathComponent("images.json"), options: .atomic)
            }
        } catch {
            isCached = true
            checkedAt = Date()
            notice = items.isEmpty ? "No se pudo obtener el Top 30 de V2 desde GitHub." :
                "Sin conexión con GitHub. Estos datos son una copia anterior."
        }
    }

    private nonisolated static func download(_ path: String, nonce: String) async throws -> Data {
        guard let url = URL(string: V2TrendFeed.base + path + "?check=" + nonce) else {
            throw V2TrendFeed.FeedError.invalid
        }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData,
                                 timeoutInterval: 22)
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("no-cache", forHTTPHeaderField: "Cache-Control")
        let (data, response) = try await URLSession.shared.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else {
            throw V2TrendFeed.FeedError.http
        }
        return data
    }
}

private enum V2TrendFilter: String, CaseIterable {
    case all = "Top 30", unexplained = "Sin explicación", noImage = "Sin imagen", working = "En curso"
}

struct V2TrendsFallbackView: View {
    @ObservedObject var feed: V2TrendsFallbackStore
    var nativeV2 = false
    @State private var filter: V2TrendFilter = .all
    @State private var search = ""
    @State private var expandedID: String?
    @State private var message = ""
    @State private var trendConfirmation: TrendConfirmation?
    @State private var reXItem: V2TrendRecord?
    @State private var pasteItem: V2TrendRecord?
    @State private var reXHints = ""
    private struct TrendConfirmation: Identifiable {
        let item: V2TrendRecord
        let action: V2OriginalSession.TrendAction
        let question: String
        var id: String { item.id + action.rawValue }
    }
    @State private var manualXPhotoShare: TTManualXPhotoShare?
    @State private var preparingXPhotoID: String?
    @State private var localMarks = Set(UserDefaults.standard.stringArray(
        forKey: "TTActualidad.v2-fallback.localMarks") ?? [])
    @Environment(\.openURL) private var openURL

    private var filtered: [V2TrendRecord] {
        feed.items.filter { item in
            let category: Bool
            switch filter {
            case .all: category = true
            case .unexplained: category = !item.isExplained
            case .noImage: category = !item.imageAvailable
            case .working: category = item.isWorking
            }
            return category && (search.isEmpty || item.name.localizedCaseInsensitiveContains(search) ||
                item.explanation.localizedCaseInsensitiveContains(search))
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: nativeV2 ? 0 : 11) {
            if !nativeV2 {
            HStack(spacing: 7) {
                Label("Respaldo V2 · GitHub", systemImage: "checkmark.shield")
                    .foregroundStyle(TTTheme.teal)
                Spacer(minLength: 4)
                if feed.isLoading { ProgressView().tint(TTTheme.teal) }
                if let at = feed.radarAt {
                    Text(at, format: .dateTime.day().month().hour().minute())
                        .monospacedDigit()
                }
            }
            .font(.system(size: 11, weight: .semibold))

            Text(feed.notice)
                .font(.caption).foregroundStyle(feed.isCached ? Color.orange : TTTheme.muted)
            TimelineView(.periodic(from: .now, by: 15)) { context in
                HStack {
                    Text("Tend. " + (feed.unreviewedCount(now: context.date).map { String($0) } ?? "—") + "/30")
                        .font(.caption.weight(.semibold))
                    Spacer()
                    Button("Actualizar R") {
                        Task { await feed.refreshSharedMarks() }
                    }
                    .font(.caption)
                    .disabled(!feed.canReadSharedMarks || feed.markPending)
                }
            }
            Text(feed.markNotice)
                .font(.caption).foregroundStyle(TTTheme.muted)
            TextField("Buscar en V2", text: $search)
                .textFieldStyle(.roundedBorder)
                .autocorrectionDisabled()
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 6), count: 2),
                      spacing: 6) {
                ForEach(V2TrendFilter.allCases, id: \.self) { option in
                    Button {
                        filter = option
                        expandedID = nil
                    } label: {
                        Text(option.rawValue + " (" + String(count(option)) + ")")
                            .font(.system(size: 11, weight: .semibold))
                            .frame(maxWidth: .infinity, minHeight: 31)
                    }
                    .buttonStyle(.bordered)
                    .tint(filter == option ? TTTheme.teal : TTTheme.muted)
                }
            }
            } else if feed.isCached {
                Text(feed.notice).font(.caption)
                    .foregroundStyle(V2NativeTheme.muted).padding(12)
            }
            if !message.isEmpty {
                Text(message).font(.caption).foregroundStyle(TTTheme.teal).padding(.horizontal, nativeV2 ? 14 : 0)
            }
            if filtered.isEmpty {
                Text(feed.isLoading ? "Cargando tendencias…" : "No hay tendencias en este filtro.")
                    .font(.caption).foregroundStyle(TTTheme.muted)
                    .padding(16)
            }
            LazyVStack(spacing: nativeV2 ? 0 : 8) {
                ForEach(nativeV2 ? feed.items : filtered) { item in
                    if nativeV2 { v2Row(item) } else { card(item) }
                }
            }
        }
        .task {
            await feed.refreshIfStale(interval: 180)
            await feed.refreshSharedMarks()
        }
        .alert(item: $trendConfirmation) { choice in
            Alert(title: Text(choice.question), message: Text(choice.item.name),
                  primaryButton: .default(Text("Confirmar")) {
                      Task { await performTrendAction(choice.item, choice.action) }
                  }, secondaryButton: .cancel())
        }
        .sheet(item: $reXItem, onDismiss: { reXHints = "" }) { item in
            VStack(alignment: .leading, spacing: 12) {
                Text("RE-X · " + item.name).font(.headline)
                Text("Aporta pistas para la nueva investigación.").font(.caption)
                TextEditor(text: $reXHints).frame(minHeight: 100)
                HStack {
                    Button("Cancelar") { reXItem = nil }
                    Spacer()
                    Button("Solicitar RE-X") {
                        let hints = reXHints
                        reXItem = nil
                        Task { await performTrendAction(item, .rex, hints: hints) }
                    }.disabled(!(10...1200).contains(reXHints.trimmingCharacters(in: .whitespacesAndNewlines).count))
                }
            }.padding().presentationDetents([.medium])
        }
        .sheet(item: $pasteItem) { item in
            if let session = feed.original, session.authenticated {
                V2ManualImageSheet(session: session, item: item) {
                    await feed.refresh()
                    await feed.refreshSharedMarks()
                    message = "Imagen asociada y verificada en V2."
                }
            }
        }
        .sheet(item: $manualXPhotoShare) { share in
            TTManualXPhotoShareSheet(text: share.text, image: share.image)
        }
    }

    private func v2Row(_ item: V2TrendRecord) -> some View {
        TimelineView(.periodic(from: .now, by: 15)) { context in
            let state = feed.markState(item, now: context.date)
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: 6) {
                    Button {
                        expandedID = expandedID == item.id ? nil : item.id
                    } label: {
                        HStack(spacing: 6) {
                            Text("T" + String(item.rank))
                                .font(.system(size: 16, weight: .bold)).monospacedDigit()
                                .foregroundStyle(V2NativeTheme.hex(state == .marked ? 0xffccd1 : 0xa5afbe))
                                .frame(width: 30, alignment: .leading)
                            VStack(alignment: .leading, spacing: 3) {
                                Text(item.name)
                                    .font(.system(size: 16, weight: .bold))
                                    .foregroundStyle(V2NativeTheme.text)
                                    .fixedSize(horizontal: false, vertical: true)
                                if let entered = item.enteredAt {
                                    Text((["reentry", "short_return"].contains(item.movement) ? "Regresó al Top 30 el: " : "En el Top 30 desde: ") + V2NativeTheme.stamp(entered))
                                        .font(.system(size: 11)).foregroundStyle(V2NativeTheme.hex(0x8797aa))
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                                if let explained = item.explainedAt {
                                    Text("Explicada: " + V2NativeTheme.stamp(explained))
                                        .font(.system(size: 11)).foregroundStyle(V2NativeTheme.hex(0xb7c2d2))
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                                if let badge = v2Age(item) {
                                    v2Badge(badge.0, fill: badge.1, ink: badge.2)
                                }
                            }.frame(maxWidth: .infinity, alignment: .leading)
                            let move = v2Movement(item)
                            v2Badge(move.0, fill: move.1, ink: move.2)
                            Circle().fill(v2Status(item)).frame(width: 9, height: 9)
                                .accessibilityLabel(item.statusLabel)
                            if item.imageAvailable {
                                Image(systemName: "photo").font(.system(size: 12))
                                    .foregroundStyle(V2NativeTheme.hex(0x9bd3ff))
                                    .accessibilityLabel("Archivo de imagen disponible; supresión no verificada")
                            }
                        }.contentShape(Rectangle())
                    }.buttonStyle(.plain)
                    Button("R") {
                        Task { await feed.toggleSharedMark(item) }
                    }
                    .buttonStyle(V2NativeChipStyle(fill: V2NativeTheme.hex(state == .marked ? 0xf9e5e7 : 0x17191f),
                                                   edge: V2NativeTheme.hex(0x6f3b40),
                                                   ink: V2NativeTheme.hex(state == .marked ? 0x83202b : 0xfa8a93), height: 28))
                    .disabled(!feed.canReadSharedMarks || state == .unknown || feed.markPending)
                    .accessibilityLabel(state == .unknown ? "R compartida desconocida" : (state == .marked ? "Quitar marca roja" : "Marcar en rojo"))
                    Button("BUS-X") { searchOnX(item) }
                        .buttonStyle(V2NativeChipStyle(fill: V2NativeTheme.hex(0x1b2b40), edge: V2NativeTheme.hex(0x718cae),
                                                       ink: V2NativeTheme.hex(0xd6eaff), height: 28, size: 10))
                }.padding(.horizontal, 14).padding(.vertical, 15)
                if expandedID == item.id {
                    v2Details(item)
                        .padding(.leading, 52).padding(.trailing, 14).padding(.bottom, 18)
                }
                Rectangle().fill(V2NativeTheme.hex(state == .marked ? 0x9a3943 : 0x272b33)).frame(height: 1)
            }.background(state == .marked ? V2NativeTheme.hex(0x6b1e27) : V2NativeTheme.base)
        }
    }

    private func v2Badge(_ text: String, fill: UInt32, ink: UInt32) -> some View {
        Text(text).font(.system(size: 10, weight: .heavy)).foregroundStyle(V2NativeTheme.hex(ink))
            .padding(.horizontal, 5).padding(.vertical, 4)
            .background(V2NativeTheme.hex(fill), in: RoundedRectangle(cornerRadius: 6))
            .fixedSize(horizontal: true, vertical: false)
    }

    private func v2Movement(_ item: V2TrendRecord) -> (String, UInt32, UInt32) {
        if let previous = item.previousRank, (1...40).contains(previous) {
            let difference = previous - item.rank
            if difference > 0 { return ("↑ " + String(difference), 0x103c2d, 0x70e3ad) }
            if difference < 0 { return ("↓ " + String(-difference), 0x4c2029, 0xff9da3) }
            return ("—", 0x252b35, 0xacb5c1)
        }
        if ["reentry", "short_return"].contains(item.movement) { return ("Vuelve", 0x32243d, 0xd9b7fa) }
        if item.movement == "entry" { return ("Nueva", 0x1a3050, 0xa6c9ff) }
        return ("—", 0x242832, 0x949dab)
    }

    private func v2Age(_ item: V2TrendRecord) -> (String, UInt32, UInt32)? {
        guard item.status == "explicada", let entered = item.enteredAt, let explained = item.explainedAt else { return nil }
        let difference = entered.timeIntervalSince(explained)
        if difference > 86400 { return ("ANTIGUA", 0x642333, 0xffd8dd) }
        if difference > 0 { return ("REVISAR", 0x463511, 0xffe5a8) }
        return ("VIGENTE", 0x123b2d, 0xa2f2ce)
    }

    private func v2Status(_ item: V2TrendRecord) -> Color {
        switch item.status {
        case "explicada": return V2NativeTheme.hex(0x3acb8e)
        case "pendiente": return V2NativeTheme.hex(0xe4ad54)
        case "en_elaboracion", "in_progress": return V2NativeTheme.hex(0x65a9f3)
        case "incidencia": return V2NativeTheme.hex(0xee6d6d)
        default: return V2NativeTheme.hex(0x8a929d)
        }
    }

    private func searchOnX(_ item: V2TrendRecord) {
        var url = URLComponents(string: "https://x.com/search")
        url?.queryItems = [URLQueryItem(name: "q", value: item.name), URLQueryItem(name: "f", value: "live")]
        if let target = url?.url { openURL(target) }
    }

    private func v2Group<Content: View>(_ title: String, fill: UInt32, border: UInt32,
                                        @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(title.uppercased()).font(.system(size: 10, weight: .bold))
                .foregroundStyle(V2NativeTheme.hex(0x9db1ce))
            content()
        }.padding(9).frame(maxWidth: .infinity, alignment: .leading)
            .background(V2NativeTheme.hex(fill), in: RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(V2NativeTheme.hex(border)))
    }

    private func v2Details(_ item: V2TrendRecord) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(item.isExplained ? V2NativeComposer.display(item) : "Todavía no hay explicación de esta revisión.")
                .font(.system(size: 14)).lineSpacing(4).textSelection(.enabled)
                .foregroundStyle(V2NativeTheme.hex(0xcbd0d9))
            if feed.hasOriginalRanking, let session = feed.original, session.authenticated {
                V2OriginalTrendImage(session: session, item: item)
            } else if let url = item.imageURL {
                AsyncImage(url: url) { phase in
                    if let image = phase.image {
                        image.resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius: 12))
                    } else if phase.error != nil {
                        Text("No se pudo cargar la imagen.").font(.caption)
                    } else { ProgressView() }
                }
                Text("Imagen de respaldo · supresión de V2 no verificada")
                    .font(.caption2).foregroundStyle(V2NativeTheme.muted)
            }
            v2Group("Publicación", fill: 0x15291f, border: 0x35664d) {
                HStack(spacing: 6) {
                    Button("P-X") { prepareManualXText(item) }.disabled(!canPrepareX(item))
                    Button("PU") {
                        trendConfirmation = .init(item: item, action: .pu,
                            question: "¿Confirmas que ya has publicado en X? Se registrará PU y R.")
                    }.disabled(!canAct(item, .pu))
                    if item.imageAvailable {
                        Button("P-IA") {
                            Task {
                                if feed.hasOriginalRanking, let session = feed.original {
                                    await prepareOriginalPhoto(item, session: session)
                                } else { await prepareManualXPhotoShare(item) }
                            }
                        }
                        .disabled((!feed.hasOriginalRanking && item.imageURL == nil) || !canPrepareX(item) || preparingXPhotoID != nil)
                    }
                }.buttonStyle(V2NativeChipStyle(fill: V2NativeTheme.hex(0x214737),
                                                edge: V2NativeTheme.hex(0x558c6d),
                                                ink: V2NativeTheme.hex(0xd6ffeb)))
            }
            v2Group("Gestión y reelaboración", fill: 0x131e2b, border: 0x334458) {
                HStack(spacing: 6) {
                    Button("REI-T") { copy(editorialPrompt(item), message: "Orden V2 copiada: pégala en ChatGPT") }
                        .accessibilityHint("Copia la orden; requiere confirmación posterior")
                    Button("RE-X") { reXHints = ""; reXItem = item }.disabled(!canAct(item, .rex))
                    Button("REI-IA") {
                        trendConfirmation = .init(item: item, action: .retryImage,
                            question: "¿Reintentar solo la imagen, sin cambiar la explicación?")
                    }.disabled(!canAct(item, .retryImage))
                }.buttonStyle(V2NativeChipStyle())
                Text("REI-T copia la orden; no la envía automáticamente.").font(.caption2).foregroundStyle(V2NativeTheme.muted)
            }
            v2Group("Imagen", fill: 0x25212b, border: 0x584b69) {
                if item.imageAvailable || (feed.hasOriginalRanking && item.imageSuppressed && item.publicImageVisible != nil) {
                    HStack(spacing: 6) {
                        Button(item.publicImageVisible == true ? "Mostrar Imagen ✓" : "Mostrar Imagen") {
                            trendConfirmation = .init(item: item, action: .showImage,
                                question: item.publicImageVisible == true ? "¿Ocultar en V1 y RSS?" : "¿Mostrar también en V1 y RSS? Los lectores pueden guardar copias.")
                        }.disabled(!canAct(item, .showImage))
                        Button(item.imageSuppressed ? "Restaurar IA" : "Quitar IA") {
                            trendConfirmation = .init(item: item, action: item.imageSuppressed ? .restoreImage : .hideImage,
                                question: item.imageSuppressed ? "¿Restaurar la imagen conservada?" : "¿Ocultar la IA en V1 y V2 sin borrar el original?")
                        }.disabled(!canAct(item, item.imageSuppressed ? .restoreImage : .hideImage))
                    }.buttonStyle(V2NativeChipStyle())
                } else {
                    VStack(alignment: .leading, spacing: 6) {
                        Button("Copiar prompt IA") { copy(imagePrompt(item), message: "Orden de imagen copiada") }
                            .disabled(!item.isExplained)
                        HStack {
                            Button("GPT IMA") { if let url = URL(string: "https://chatgpt.com/images/") { openURL(url) } }
                            Button("Pegar IA") { pasteItem = item }
                                .disabled(!feed.hasOriginalRanking || feed.isLoading || feed.markPending ||
                                          feed.original?.canSaveManualImage(item) != true)
                        }
                    }.buttonStyle(V2NativeChipStyle())
                }
            }
            if !feed.hasOriginalRanking {
                Text("Acciones privadas no disponibles sin sesión V2.")
                    .font(.caption2).foregroundStyle(V2NativeTheme.muted)
            }
        }
    }

    private func canAct(_ item: V2TrendRecord, _ action: V2OriginalSession.TrendAction) -> Bool {
        feed.hasOriginalRanking && !feed.isLoading && !feed.markPending &&
            (feed.original?.available(item, action) ?? false)
    }

    @MainActor private func performTrendAction(_ item: V2TrendRecord, _ action: V2OriginalSession.TrendAction, hints: String = "") async {
        guard canAct(item, action), let session = feed.original else { return }
        do {
            try await session.trendAction(item, action: action, hints: hints)
            await feed.refresh()
            await feed.refreshSharedMarks()
            message = action == .rex || action == .retryImage ?
                "Solicitud registrada en V2; elaboración pendiente." : "Operación confirmada por V2."
        } catch {
            message = "Resultado no confirmado. Actualiza antes de repetir."
            await feed.refresh()
            await feed.refreshSharedMarks()
        }
    }

    private func count(_ filter: V2TrendFilter) -> Int {
        switch filter {
        case .all: return feed.items.count
        case .unexplained: return feed.items.filter { !$0.isExplained }.count
        case .noImage: return feed.items.filter { !$0.imageAvailable }.count
        case .working: return feed.items.filter(\.isWorking).count
        }
    }

    @ViewBuilder private func card(_ item: V2TrendRecord) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Button {
                expandedID = expandedID == item.id ? nil : item.id
            } label: {
                HStack(spacing: 9) {
                    Text("#" + String(item.rank))
                        .font(.system(size: 12, weight: .heavy))
                        .foregroundStyle(.white)
                        .frame(width: 37, height: 32)
                        .background(item.isExplained ? TTTheme.teal : Color.orange,
                                    in: RoundedRectangle(cornerRadius: 8))
                    VStack(alignment: .leading, spacing: 3) {
                        Text(item.name).font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(.white).lineLimit(1)
                        Text(item.statusLabel).font(.system(size: 10))
                            .foregroundStyle(TTTheme.muted).lineLimit(1)
                    }
                    Spacer(minLength: 0)
                    if item.imageAvailable {
                        Image(systemName: "photo.fill").foregroundStyle(TTTheme.teal)
                    }
                    if localMarks.contains(item.id) {
                        Image(systemName: "flag.fill").foregroundStyle(.orange).accessibilityLabel("Marca local, no sincronizada")
                    }
                    Image(systemName: expandedID == item.id ? "chevron.up" : "chevron.down")
                        .foregroundStyle(TTTheme.muted)
                }
            }
            .buttonStyle(.plain)
            TimelineView(.periodic(from: .now, by: 15)) { context in
                let state = feed.markState(item, now: context.date)
                HStack {
                    Button {
                        Task { await feed.toggleSharedMark(item) }
                    } label: {
                        Text("R")
                            .font(.caption.weight(.bold))
                            .foregroundStyle(state == .marked ? Color.white : Color.red)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 5)
                            .background(state == .marked ? Color.red : Color.clear,
                                        in: RoundedRectangle(cornerRadius: 6))
                            .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Color.red.opacity(0.5)))
                    }
                    .buttonStyle(.plain)
                    .disabled(!feed.canReadSharedMarks || state == .unknown || feed.markPending)
                    .accessibilityLabel(state == .unknown ? "R compartida desconocida" : (state == .marked ? "Quitar R compartida" : "Marcar R compartida"))
                    Text(state == .unknown ? "Estado R no verificado" : (state == .marked ? "Revisada" : "Sin R"))
                        .font(.caption2).foregroundStyle(TTTheme.muted)
                    Spacer()
                }
            }
            if expandedID == item.id {
                Text("V2 · Revisión " + String(item.revision))
                    .font(.caption2.weight(.medium)).foregroundStyle(TTTheme.teal)
                if let date = item.explainedAt {
                    Text("Explicada: " + date.formatted(.dateTime.day().month().hour().minute()))
                        .font(.caption2).foregroundStyle(TTTheme.muted)
                }
                if item.isExplained {
                    Text(item.explanation).font(.system(size: 13)).textSelection(.enabled)
                        .foregroundStyle(.white.opacity(0.94))
                } else {
                    Text("Todavía no hay explicación de esta revisión.")
                        .font(.subheadline).foregroundStyle(TTTheme.muted)
                }
                if let image = item.imageURL {
                    AsyncImage(url: image) { phase in
                        if let loaded = phase.image {
                            loaded.resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius: 10))
                        } else if phase.error != nil {
                            Text("La imagen no se pudo cargar desde GitHub.")
                                .font(.caption).foregroundStyle(.orange)
                        } else { ProgressView().tint(TTTheme.teal) }
                    }
                } else if item.imageAvailable {
                    Text("V2 registra una imagen, pero su archivo no está disponible en esta copia.")
                        .font(.caption).foregroundStyle(TTTheme.muted)
                } else {
                    Label("Sin imagen", systemImage: "photo")
                        .font(.caption).foregroundStyle(TTTheme.muted)
                }
                HStack(spacing: 7) {
                    action("Copiar texto", "doc.on.doc", disabled: !item.isExplained) {
                        copy(item.explanation, message: "Explicación V2 copiada")
                    }
                    action(item.isExplained ? "Copiar REI-T" : "Copiar orden editorial",
                           "arrow.triangle.2.circlepath") {
                        copy(editorialPrompt(item), message: "Orden V2 copiada: pégala en ChatGPT")
                    }
                }
                HStack(spacing: 7) {
                    action("Copiar imagen", "sparkles", disabled: !item.isExplained || item.imageAvailable) {
                        copy(imagePrompt(item), message: "Orden de imagen copiada")
                    }
                    action(localMarks.contains(item.id) ? "Quitar marca local" : "Marcar local",
                           "flag") {
                        if !localMarks.insert(item.id).inserted { localMarks.remove(item.id) }
                        UserDefaults.standard.set(Array(localMarks),
                                                  forKey: "TTActualidad.v2-fallback.localMarks")
                        message = "Marca solo en este iPhone; no modifica V2."
                    }
                }
                HStack(spacing: 7) {
                    action("P-X", "square.and.arrow.up",
                           disabled: !canPrepareX(item)) {
                        prepareManualXText(item)
                    }
                    action("Ficha V1", "link", disabled: V2TrendXDraft.permalink(for: item.id) == nil) {
                        if let link = V2TrendXDraft.permalink(for: item.id),
                           let url = URL(string: link) { openURL(url) }
                    }
                }
                action("Publicar en X · foto", "square.and.arrow.up",
                       disabled: item.imageURL == nil ||
                           !canPrepareX(item) ||
                           preparingXPhotoID != nil) {
                    Task { await prepareManualXPhotoShare(item) }
                }
                if preparingXPhotoID == item.id {
                    ProgressView("Preparando foto para X…")
                        .font(.caption).tint(TTTheme.teal)
                }
                HStack(spacing: 7) {
                    action("BUS-X", "magnifyingglass") {
                        var url = URLComponents(string: "https://x.com/search")
                        url?.queryItems = [URLQueryItem(name: "q", value: item.name),
                                           URLQueryItem(name: "f", value: "live")]
                        if let target = url?.url { openURL(target) }
                    }
                    action("Abrir ChatGPT", "arrow.up.right.square") {
                        if let url = item.chatURL { openURL(url) }
                        else if let url = URL(string: "https://chatgpt.com/") { openURL(url) }
                    }
                }
                Text("Las órdenes copiadas necesitan pegarse y verificarse en ChatGPT. " +
                     "Copiar REI-T usa el buzón oficial de GitHub; la elaboración se completará después en V2. " +
                     "Las decisiones privadas de V2 no se ejecutan aquí. " +
                     "En X, comprueba que aparecen texto y foto antes de publicar.")
                    .font(.caption2).foregroundStyle(TTTheme.muted)
            }
        }
        .padding(11)
        .background(TTTheme.panel, in: RoundedRectangle(cornerRadius: 12))
    }

    private func action(_ label: String, _ icon: String, disabled: Bool = false,
                        run: @escaping () -> Void) -> some View {
        Button(action: run) {
            Label(label, systemImage: icon)
                .font(.system(size: 11, weight: .semibold))
                .frame(maxWidth: .infinity, minHeight: 34)
        }
        .buttonStyle(.bordered)
        .disabled(disabled)
    }

    private func copy(_ text: String, message: String) {
        UIPasteboard.general.string = text
        self.message = message
        UINotificationFeedbackGenerator().notificationOccurred(.success)
    }

    @MainActor private func prepareOriginalPhoto(_ item: V2TrendRecord, session: V2OriginalSession) async {
        guard feed.hasOriginalRanking, session.authenticated, preparingXPhotoID == nil,
              let caption = xDraft(item) else { return }
        preparingXPhotoID = item.id
        defer { preparingXPhotoID = nil }
        do {
            let data = try await session.trendImage(item)
            guard feed.hasOriginalRanking, session.authenticated, canPrepareX(item),
                  feed.items.contains(where: { $0.id == item.id && $0.revision == item.revision && $0.imageAvailable }),
                  let photo = UIImage(data: data) else { return }
            UIPasteboard.general.string = caption
            manualXPhotoShare = TTManualXPhotoShare(text: caption, image: photo)
        } catch { message = "No se pudo verificar la imagen privada. No se ha publicado nada." }
    }

    private func xDraft(_ item: V2TrendRecord) -> String? {
        nativeV2 ? V2NativeComposer.post(item) : V2TrendXDraft.post(from: item.explanation, trendID: item.id)
    }

    private func canPrepareX(_ item: V2TrendRecord) -> Bool {
        !feed.isCached && item.status == "explicada" &&
        xDraft(item) != nil
    }

    private func prepareManualXText(_ item: V2TrendRecord) {
        guard canPrepareX(item),
              feed.items.contains(where: { $0.id == item.id && $0.revision == item.revision && $0.explanation == item.explanation }),
              let draft = xDraft(item) else {
            message = "Actualiza V2 antes de preparar la publicación."
            return
        }
        var target = URLComponents(string: "https://x.com/intent/tweet")
        target?.queryItems = [URLQueryItem(name: "text", value: draft)]
        guard let url = target?.url else { return }
        UIPasteboard.general.string = draft
        message = "Texto preparado para X. Revisa y publica manualmente; no se registra PU."
        openURL(url)
    }

    // Reuse the existing iPhone share sheet. X may accept the image but drop
    // the accompanying text, so retain the exact X-ready caption in clipboard.
    // Never call an X publishing API or mark a post as actually published.
    @MainActor private func prepareManualXPhotoShare(_ item: V2TrendRecord) async {
        guard preparingXPhotoID == nil, canPrepareX(item),
              let url = item.imageURL, url.scheme == "https",
              url.host == "raw.githubusercontent.com",
              let draft = xDraft(item),
              feed.items.contains(where: { $0.id == item.id && $0.revision == item.revision }) else {
            message = "No hay texto y foto verificados para esta revisión. Actualiza el Top 30."
            return
        }
        preparingXPhotoID = item.id
        defer { preparingXPhotoID = nil }
        do {
            var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData)
            request.timeoutInterval = 20
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200,
                  !data.isEmpty, data.count <= 20_000_000,
                  let photo = UIImage(data: data) else {
                message = "No se pudo descargar la foto de V2. No se ha publicado nada."
                return
            }
            guard canPrepareX(item), feed.items.contains(where: { $0.id == item.id && $0.revision == item.revision && $0.imageURL == item.imageURL && $0.explanation == item.explanation }) else {
                message = "La tendencia cambió durante la descarga. Actualiza V2 antes de compartir."
                return
            }
            UIPasteboard.general.string = draft
            message = "Elige X y verifica texto y foto. Si X omite el texto, pégalo: " +
                      "ya está copiado. Solo tú puedes pulsar Publicar."
            manualXPhotoShare = TTManualXPhotoShare(text: draft, image: photo)
        } catch {
            message = "Error al preparar la foto de V2. No se ha publicado nada."
        }
    }

    private func editorialPrompt(_ item: V2TrendRecord) -> String {
        if item.isExplained { return V2MobileRePrompt.build(item) }
        return """
        TT_ACTUALIDAD_V2_MANUAL_EDITORIAL_V1 | Solicitud \(item.isExplained ? "REI-T de una explicación existente" : "de explicación inicial") para la tendencia V2 \(item.name).

        Repositorio: fabricelop/europapress-rss. Rama EXCLUSIVA de V2: \(V2TrendFeed.branch).
        Identificador exacto: \(item.id). Revisión actual en el móvil: \(item.revision). Posición: \(item.rank).

        Antes de investigar, relee en GitHub v2/ttendencias/state/web-top30.json y el historial y cola autoritativos V2; revalida identidad y revisión. No utilices trends/ de main, ni la cola TTendencias V1.
        Investiga la causa con fuentes y fechas actuales, sin inventar hechos. Si se trata de un partido terminado, incluye el marcador FINAL verificado. No publiques en X.
        Si existe un circuito oficial V2 y comprobable para solicitar y aplicar esta reelaboración sin Cloudflare, úsalo solo respetando identidad, revisión, concurrencia e idempotencia, y verifica el resultado persistido. Si NO puedes hacerlo con seguridad, entrega la investigación como BORRADOR en este chat y declara expresamente que NO se ha encolado ni asociado a V2. No edites directamente la cola ni prometas éxito sin recibo. No modifiques V1, Noticias ni las marcas privadas.
        """
    }

    private func imagePrompt(_ item: V2TrendRecord) -> String {
        """
        TT_ACTUALIDAD_V2_IMAGEN_MANUAL_V1 | Genera UNA SOLA imagen GAG original para la tendencia V2 "\(item.name)" (ID \(item.id), revisión \(item.revision)). Usa ImageGen en este chat y basa el humor solo en los hechos contrastados del texto siguiente, sin copiar párrafos en la imagen.

        TEXTO DE REFERENCIA (no lo reescribas):
        \(item.explanation)

        No publiques en X ni modifiques V1. Si no dispones del circuito oficial de asociación de imágenes con la revisión exacta de V2, declara que la imagen está generada pero NO asociada; no inventes un recibo.
        """
    }
}
