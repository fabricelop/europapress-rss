#!/usr/bin/env python3
"""Prepare an isolated source COPY of TTActualidad build 117. No GitHub writes or build."""
import argparse, hashlib, shutil
from pathlib import Path

BASE='a123d84675fa6f49441328848c3a8f941f03afc0'
HASHES={
 'TTActualidad/V2OriginalSession.swift':'fd515376cad5ab45688620383b8abdaeb472d427',
 'TTActualidad/V2NativeDashboard.swift':'e4be7e82f7af9e24813601af0d98ffdb06f363f5',
 'TTActualidad/V2TrendsFallback.swift':'1f78d10b09d562ec433c8d9e90eba23e0ec0d24f',
 'TTActualidad/V2OriginalNews.swift':'e54b945d34ecde47adb9ae01cdb1408eb6238328',
 'TTActualidad/TTActualidadApp.swift':'dbd81e57df88d64b5b44727b23340653e3ee62a9',
 'project.yml':'bba27bcdde8090f557f31b08d18f5b9394a15988',
 'Shared/RefreshLiveCountsIntent.swift':'de622ee10be4770c067404b7c7ce04b868222d7b',
 'TTActualidad/V2SharedMarkPolicy.swift':'be9e79639db1d9c830620ddb66ab266fea7c362f',
}

def gitsha(data): return hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()
def replace(s,a,b):
 if s.count(a)!=1: raise ValueError(f'Unexpected anchor ({s.count(a)}): {a[:90]}')
 return s.replace(a,b,1)

def session(s):
 s=replace(s,'    private let transport: Transport','''    private let transport: Transport
    private let nativeLab = V2SupabaseNativeClient()
    var labMode: Bool { true }''')
 s=replace(s,'        generation = UUID()\n        cookie = nil','        generation = UUID()\n        nativeLab.clear()\n        cookie = nil')
 # The copy keeps the original logic behind an unreachable branch, but all
 # network exchange in the lab is explicitly routed before it.
 s=replace(s,'image: Bool = false, bolImage: Bool = false)\n    async throws -> (Data, HTTPURLResponse) {','''image: Bool = false, bolImage: Bool = false, operationID: UUID? = nil)
    async throws -> (Data, HTTPURLResponse) {
        if labMode {
            guard !login, authenticated, !bolImage else { throw Failure.refused }
            let current = generation
            do {
                let result: (Data, HTTPURLResponse)
                if image {
                    guard body == nil else { throw Failure.refused }
                    result = try await nativeLab.trendImage(path: path)
                    let digest = SHA256.hash(data: result.0).map { String(format: "%02x", $0) }.joined()
                    guard result.1.value(forHTTPHeaderField: "ETag") == "\\\"" + digest + "\\\"" else { throw Failure.invalidResponse }
                } else {
                    result = try await nativeLab.exchange(path, body: body, requestID: operationID?.uuidString.lowercased())
                }
                guard current == generation else { throw Failure.invalidResponse }
                return result
            } catch V2SupabaseNativeClient.Failure.unauthorized {
                clear(); notice = "Sesión Supabase caducada. Conecta de nuevo."; throw Failure.unauthorized
            } catch V2SupabaseNativeClient.Failure.staleRanking {
                throw Failure.staleRanking
            } catch {
                throw Failure.refused
            }
        }''')
 s=replace(s,'    func login(_ password: String) async {\n        guard !busy else { return }','''    func login(_ password: String, email: String? = nil) async {
        guard !busy else { return }
        if labMode {
            clear(); busy = true
            defer { busy = false }
            do {
                try await nativeLab.login(email: email ?? "", password: password)
                authenticated = true
                notice = "Sesión de laboratorio Supabase confirmada. Sin efectos externos."
            } catch { clear(); notice = "No se pudo verificar el acceso Supabase o el Top 30 reciente." }
            return
        }''')
 s=replace(s,'    func newsImage(_ item: V2OriginalNewsPage.Article) async throws -> Data {','''    func newsImage(_ item: V2OriginalNewsPage.Article) async throws -> Data {
        if labMode {
            let marker = "/api/news-master-image/" + item.id
            guard authenticated, item.origin == "trend_hourly", item.published_at == nil,
                  item.image_url == marker, newsPage?.items.contains(where: {
                      $0.id == item.id && $0.image_url == marker && $0.verified_at == item.verified_at && $0.published_at == nil
                  }) == true else { throw Failure.staleRanking }
            let current = generation
            let result = try await nativeLab.newsImage(eventID: item.id, verifiedAt: item.verified_at)
            let digest = SHA256.hash(data: result.0).map { String(format: "%02x", $0) }.joined()
            guard result.1.value(forHTTPHeaderField: "ETag") == "\\\"" + digest + "\\\"",
                  current == generation, authenticated, newsPage?.items.contains(where: {
                      $0.id == item.id && $0.image_url == marker && $0.verified_at == item.verified_at && $0.published_at == nil
                  }) == true else { throw Failure.staleRanking }
            return result.0
        }''')
 s=replace(s,'        return .init(capturedAt: captured, marks: marks, complete: true)',
    '''        if labMode {
            guard let known = root["known_entries"] as? [String:String], let complete = root["complete"] as? Bool else { throw Failure.invalidResponse }
            var parsed: [String:Date] = [:]
            for (id, stamp) in known {
                guard let date = V2TrendFeed.date(stamp), let expected = entries[id], V2TrendFeed.date(expected) == date else { throw Failure.staleRanking }
                parsed[id] = date
            }
            return .init(capturedAt: captured, marks: marks, complete: complete, knownEntries: parsed)
        }
        return .init(capturedAt: captured, marks: marks, complete: true)''')
 s=replace(s,'        if cookie != nil { _ = try? await exchange("/api/logout", body: [:]) }','        if labMode { await nativeLab.logout() }\n        else if cookie != nil { _ = try? await exchange("/api/logout", body: [:]) }')
 s=replace(s,'"trend_id": request.trendID, "entered_top30_at": originalStamp, "marked": request.marked\n        ])','"trend_id": request.trendID, "entered_top30_at": originalStamp, "marked": request.marked\n        ], operationID: request.operationID)')
 s=replace(s,'enum TrendAction: String { case pu, rex, retryImage, showImage, hideImage, restoreImage }','enum TrendAction: String { case pu, rex, restart, retryImage, showImage, hideImage, restoreImage }')
 s=replace(s,'        if action == .rex && item.status == "incidencia" {','''        if action == .restart { return labMode && ["explicada", "pendiente", "en_elaboracion", "incidencia"].contains(item.status) && !submitted.contains(key) }
        if action == .rex && item.status == "incidencia" {''')
 s=replace(s,'case .pu, .rex: return !submitted.contains(key)','case .pu, .rex, .restart: return !submitted.contains(key)')
 s=replace(s,'        case .retryImage: path = "/api/trend-image-retry"','        case .restart:\n            path = "/api/re-explain"\n            body["entered_top30_at"] = stamp\n        case .retryImage: path = "/api/trend-image-retry"')
 s=replace(s,'if action == .rex || action == .retryImage { submitted.insert(key) }','if action == .rex || action == .restart || action == .retryImage { submitted.insert(key) }')
 s=replace(s,'        case .retryImage:\n            guard reply["queued"]','        case .restart:\n            guard reply["queued"] as? Bool == true, reply["base_revision"] as? Int == item.revision, reply["marked_red"] as? Bool == false else { throw Failure.unconfirmed }\n        case .retryImage:\n            guard reply["queued"]')
 s=replace(s,'        guard authenticated,\n              path == "/api/manual-v2-image/catalog"','        guard !labMode, authenticated,\n              path == "/api/manual-v2-image/catalog"')
 s=replace(s,'        guard authenticated, !busy, !actionBusy,\n              revisions[item.id]','        guard !labMode, authenticated, !busy, !actionBusy,\n              revisions[item.id]')
 s=replace(s,'    func checkConnection() async {\n        guard !busy','''    func labBulletin(_ selection: [String:Int], requestID: UUID) async throws -> String {
        guard labMode, authenticated, !actionBusy else { throw Failure.unauthorized }
        actionBusy = true; defer { actionBusy = false }
        return try await nativeLab.bulletin(selection: selection, requestID: requestID)
    }

    func checkConnection() async {
        if labMode { connectionCheck = "Servidor Supabase del laboratorio. El acceso se verifica al iniciar sesión."; return }
        guard !busy''')
 s=replace(s,'    @Published private(set) var publicationCount: Int?',r'''    struct PUEntry: Identifiable {
        let id: String
        let name: String
        let date: Date
    }
    @Published private(set) var publicationEntries: [PUEntry] = []
    @Published private(set) var newsPublicationEntries: [PUEntry] = []
    @Published private(set) var publicationCount: Int?''')
 s=replace(s,'        publicationCount = nil\n        newsPublicationCount = nil','        publicationCount = nil\n        newsPublicationCount = nil\n        publicationEntries = []; newsPublicationEntries = []')
 s=replace(s,'    func refreshPublicationCount() async {',r'''    private func decodePUEntries(_ events: [[String:Any]]) throws -> [PUEntry] {
        guard events.count <= 1000 else { throw Failure.invalidResponse }
        var ids=Set<String>()
        let now=Date()
        let rows = try events.map { row -> PUEntry in
            guard let id=row["event_id"] as? String,!id.isEmpty,id.count<=80,ids.insert(id).inserted,
                  let ms=row["pressed_at_ms"] as? NSNumber,ms.doubleValue.isFinite else { throw Failure.invalidResponse }
            let date=Date(timeIntervalSince1970:ms.doubleValue/1000)
            guard (-30...86520).contains(now.timeIntervalSince(date)) else { throw Failure.invalidResponse }
            let name=(row["trend_name"] as? String) ?? (row["title"] as? String) ?? id
            return PUEntry(id:id,name:String(name.prefix(500)),date:date)
        }
        return rows.sorted { $0.date > $1.date }
    }

    func restoreLabSession() async {
        guard labMode, !authenticated, !busy else {return}
        busy=true;defer {busy=false}
        do {
            if try await nativeLab.restore() {
                authenticated=true
                notice=nativeLab.sessionSaved ? "Sesión Supabase recuperada." : "Sesión recuperada; Llavero no disponible."
            }
        } catch {notice="No se pudo recuperar la sesión; vuelve a conectar si persiste."}
    }

    func refreshPublicationCount() async {''')
 s=replace(s,'            publicationCount = count\n        } catch { publicationCount = nil }','            publicationEntries = try decodePUEntries(events)\n            publicationCount = count\n        } catch { publicationCount = nil; publicationEntries = [] }')
 s=replace(s,'            newsPublicationCount = count\n        } catch { newsPublicationCount = nil }','            newsPublicationEntries = try decodePUEntries(events)\n            newsPublicationCount = count\n        } catch { newsPublicationCount = nil; newsPublicationEntries = [] }')
 s=replace(s,'            publicationCount = count\n            return','            publicationEntries = try decodePUEntries(events)\n            publicationCount = count\n            return')
 s=replace(s,'notice = "Sesión de laboratorio Supabase confirmada. Sin efectos externos."','notice = nativeLab.sessionSaved ? "Sesión Supabase guardada en el Llavero." : "Sesión confirmada; el Llavero no está disponible."')
 return s

def dashboard(s):
 s=replace(s,'    @State private var password = ""','    @State private var password = ""\n    @State private var email = ""')
 s=replace(s,'            if url.host == "listas" { showLegacy = true }','            if url.host == "listas" { if !original.labMode { showLegacy = true } }')
 s=replace(s,'            if request != nil { showLegacy = true }','            if request != nil && !original.labMode { showLegacy = true }')
 s=replace(s,'V2NativeBulletinSheet(items: feed.items, capturedAt: feed.isCached ? nil : feed.radarAt)','V2NativeBulletinSheet(items: feed.items, capturedAt: feed.isCached ? nil : feed.radarAt, session: original)')
 s=replace(s,'Text("Acceso al servidor V2 original. Introduce la misma contraseña de V2 solo desde un entorno autorizado. No se guarda en el iPhone.")','Text("Laboratorio Supabase. Introduce las credenciales de pruebas, no la contraseña de Cloudflare. No se guardan en el iPhone.")')
 s=replace(s,'                    SecureField("Contraseña de V2", text: $password)','''                    TextField("Correo de Supabase", text: $email)
                        .textContentType(.emailAddress).keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never).autocorrectionDisabled().textFieldStyle(.roundedBorder)
                    SecureField("Contraseña de Supabase", text: $password)''')
 s=replace(s,'await original.login(entered)','await original.login(entered, email: email)')
 s=replace(s,'.disabled(original.busy || !(16...256).contains(password.utf16.count))','.disabled(original.busy || email.isEmpty || password.isEmpty || password.utf16.count > 256)')
 s=replace(s,'Text("R, PU, Noticias, RE-X, REI-IA y visibilidad utilizan el servidor original cuando está disponible. BOL sigue copiando el prompt.")','Text("LABORATORIO · Acciones persistentes en Supabase. No publica, no inicia consumidores, no modifica V1/V2.")')
 s=replace(s,'                Button("Abrir aplicación anterior") {\n                    openLegacyAfterInfo = true\n                    showInfo = false\n                }.buttonStyle(V2NativeChipStyle())','                // No legacy dashboard in the isolated lab.')
 s=replace(s,'            Button("Abrir aplicación anterior") { showLegacy = true }\n                .buttonStyle(V2NativeChipStyle())','            // Legacy dashboard unavailable in lab.')
 a=s.index('        .fullScreenCover(isPresented: $showLegacy) {')
 b=s.index('\n    }\n\n    @State private var openLegacyAfterInfo',a)
 s=s[:a]+s[b:]
 s=replace(s,'    let capturedAt: Date?\n    @State private var copied = false','''    let capturedAt: Date?
    @ObservedObject var session: V2OriginalSession
    @State private var copied = false
    @State private var submitting = false
    @State private var receipt = ""
    @State private var requestID = UUID()''')
 s=replace(s,'Text("Copia la orden y pégala en ChatGPT para investigar las tendencias. No inicia BOL automáticamente ni guarda noticias en V2.")','Text("La selección se guarda en la cola de Supabase. No se inicia el consumidor editorial ni se publica nada.")')
 a=s.index('                Button(copied ? "Copiado ✓" : "Copiar prompt BOL")')
 b=s.index('            Text("Solo puedes copiar una selección de un Top 30 reciente y completo.")',a)
 s=s[:a]+'''                Button(copied ? "Registrado ✓" : "Generar boletín") {
                    let selected = Dictionary(uniqueKeysWithValues: items.filter { selection.contains($0.id) }.map { ($0.id, $0.revision) })
                    submitting = true
                    Task {
                        defer { submitting = false }
                        do { receipt = "Solicitud de laboratorio: " + (try await session.labBulletin(selected, requestID: requestID)); copied = true }
                        catch { receipt = "No confirmado. Actualiza antes de repetir." }
                    }
                }.buttonStyle(V2NativeChipStyle(fill: V2NativeTheme.hex(0x146357)))
                    .disabled(submitting || copied || !session.authenticated || selection.isEmpty || capturedAt == nil)
            }
            if !receipt.isEmpty { Text(receipt).font(.caption).foregroundStyle(V2NativeTheme.muted) }
'''+s[b:]
 s=replace(s,'if !selection.insert(item.id).inserted { selection.remove(item.id) }','if !submitting, !selection.insert(item.id).inserted { selection.remove(item.id) }')
 s=replace(s,'Button("Seleccionar todas") { selection = Set(items.map(\\.id)) }','Button("Seleccionar todas") { if !submitting { selection = Set(items.map(\\.id)) } }')
 s=replace(s,'Button("Quitar selección") { selection.removeAll() }','Button("Quitar selección") { if !submitting { selection.removeAll() } }')
 s=replace(s,'Text("Solo puedes copiar una selección de un Top 30 reciente y completo.")','Text("Solo puedes registrar una selección de un Top 30 reciente y completo.")')
 s=replace(s,'.onChange(of: selection) { _, _ in copied = false }','.onChange(of: selection) { _, _ in if !submitting { copied = false; requestID = UUID(); receipt = "" } }')
 s=replace(s,'        .task {\n            await refresh()','        .task {\n            await original.restoreLabSession()\n            await refresh()')
 s=replace(s,'                    if original.authenticated { await refresh() }\n                    else { await feed.refreshIfStale(interval: 180) }','                    if !original.authenticated { await original.restoreLabSession() }\n                    if original.authenticated { await refresh() }\n                    else { await feed.refreshIfStale(interval: 180) }')
 s=replace(s,'Text("Laboratorio Supabase. Introduce las credenciales de pruebas, no la contraseña de Cloudflare. No se guardan en el iPhone.")','Text("Supabase. La sesión se conserva en el Llavero del iPhone; nunca la contraseña. Cerrar sesión elimina la sesión guardada.")')
 a=s.index('        .sheet(isPresented: $showPU) {'); b=s.index('        .sheet(isPresented: $showInfo',a)
 s=s[:a]+replace(s[a:b],'                Spacer()\n            }.padding(20).background(V2NativeTheme.header)\n                .presentationDetents([.medium])',r'''                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 10) {
                        ForEach(news ? original.newsPublicationEntries : original.publicationEntries) { entry in
                            HStack(alignment: .firstTextBaseline, spacing: 12) {
                                Text(entry.date.formatted(date: .abbreviated, time: .shortened))
                                    .font(.caption).monospacedDigit().foregroundStyle(V2NativeTheme.muted)
                                Text(entry.name).font(.subheadline)
                                Spacer(minLength: 0)
                            }
                            Divider()
                        }
                    }
                }
            }.padding(20).background(V2NativeTheme.header)
                .presentationDetents([.medium, .large])
                .task { if news { await original.refreshNewsPublicationCount() } else { await original.refreshPublicationCount() } }''')+s[b:]
 return s

def fallback(s):
 # Disable raw-GitHub fallback and cached production rows in the lab copy.
 s=replace(s,'        self.marksProvider = marksProvider ?? original\n        if let data','        self.marksProvider = marksProvider ?? original\n        if original?.labMode == true { notice = "Conecta con Supabase para cargar el laboratorio."; return }\n        if let data')
 s=replace(s,'        let nonce = String(Int(Date().timeIntervalSince1970))\n        do {','        if original?.labMode == true { notice = "Conecta con Supabase. Sin respaldo de producción."; return }\n        let nonce = String(Int(Date().timeIntervalSince1970))\n        do {')
 s=replace(s,'Button("REI-T") { copy(editorialPrompt(item), message: "Orden V2 copiada: pégala en ChatGPT") }\n                        .accessibilityHint("Copia la orden; requiere confirmación posterior")','''Button("REI-T") {
                        trendConfirmation = .init(item: item, action: .restart, question: "¿Solicitar reinicio en el laboratorio Supabase?")
                    }.disabled(!canAct(item, .restart))''')
 s=replace(s,'Text("REI-T copia la orden; no la envía automáticamente.")','Text("REI-T registra una solicitud en Supabase; consumidor desactivado.")')
 s=replace(s,'Button("Copiar prompt IA") { copy(imagePrompt(item), message: "Orden de imagen copiada") }\n                            .disabled(!item.isExplained)','Button("Copiar prompt IA") { message = "No habilitado en el laboratorio." }\n                            .disabled(true)')
 s=replace(s,'message = action == .rex || action == .retryImage ?','message = action == .rex || action == .restart || action == .retryImage ?')
 s=replace(s,'            guard snapshot.complete, Date().timeIntervalSince(snapshot.capturedAt) >= -30,','            guard (snapshot.complete || (original?.labMode == true && snapshot.knownEntries != nil)), Date().timeIntervalSince(snapshot.capturedAt) >= -30,')
 s=replace(s,'            markNotice = "R compartida: estado confirmado."','            markNotice = snapshot.complete ? "R: estado completo confirmado." : "R: solo estados conocidos del laboratorio."')
 s=replace(s,'        !feed.isCached && item.status == "explicada" &&\n        xDraft(item) != nil','        !feed.isCached && item.status == "explicada" && !item.reInProgress &&\n        (feed.original?.labMode != true || (feed.original?.authenticated == true && feed.hasOriginalRanking && feed.radarAt.map { (-30...2700).contains(Date().timeIntervalSince($0)) } == true)) &&\n        xDraft(item) != nil')
 # Keep all unrelated confirmed marks visible while awaiting the write.
 s=replace(s,'        markGeneration += 1\n        sharedMarks = nil\n        markNotice = "R: esperando confirmación de V2…"','        markGeneration += 1\n        markNotice = "R: esperando confirmación de Supabase…"')
 s=replace(s,'                markNotice = "R: resultado no confirmado. Actualiza antes de reintentar."\n                return','                sharedMarks = sharedMarks?.without(request.trendID)\n                markNotice = "R: resultado no confirmado. Actualiza antes de reintentar."\n                return')
 s=replace(s,'        } catch {\n            markNotice = "R: resultado no confirmado. Actualiza antes de reintentar."','        } catch {\n            sharedMarks = sharedMarks?.without(request.trendID)\n            markNotice = "R: resultado no confirmado. Actualiza antes de reintentar."')
 return s

def news(s):
 return replace(s,'}.disabled(item.published_at != nil || session.newsLoading)\n                                if item.origin','}.disabled(!session.authenticated || item.published_at != nil || session.newsLoading)\n                                if item.origin')

def app(s):
 return '''import SwiftUI

// Isolated lab entry point: no EditorialStore, background legacy sync,
// production quick-action delegate or automatic Live Activity refresh.
@main
struct TTActualidadApp: App {
    var body: some Scene {
        WindowGroup { V2NativeDashboard() }
    }
}
'''

def live_intent(s):
 a=s.index('    func perform() async throws -> some IntentResult {')
 b=s.index('\n}\n\nprivate enum LiveCountsSource',a)
 return s[:a]+'    func perform() async throws -> some IntentResult { return .result() }'+s[b:]

def project(s):
 # The user explicitly authorizes replacing build 117. Keep the original
 # bundle identifier; installation also requires the same signing identity.
 assert s.count('PRODUCT_BUNDLE_IDENTIFIER: com.fabricelop.ttactualidad.native\n')==1
 s=s.replace('"0.4.92"','"0.4.99"').replace('"117"','"124"')
 s=replace(s,'        NSSupportsLiveActivities: true\n','        NSSupportsLiveActivities: false\n')
 s=replace(s,'    dependencies:\n      - target: TTActualidadLive\n','')
 s=replace(s,'        TTActualidadLive: all\n','')
 return s

def mark_policy(s):
 s=replace(s,'        let complete: Bool','''        let complete: Bool
        let knownEntries: [String:Date]?
        init(capturedAt: Date, marks: [String:Date], complete: Bool, knownEntries: [String:Date]? = nil) {
            self.capturedAt=capturedAt;self.marks=marks;self.complete=complete;self.knownEntries=knownEntries
        }
        func without(_ id: String) -> Self {
            guard var known=knownEntries else {return .init(capturedAt:capturedAt,marks:[:],complete:false)}
            known.removeValue(forKey:id)
            var retained=marks;retained.removeValue(forKey:id)
            return .init(capturedAt:capturedAt,marks:retained,complete:false,knownEntries:known)
        }''')
 s=replace(s,'guard let snapshot, snapshot.complete, let entered = episode.enteredAt,','guard let snapshot, let entered = episode.enteredAt,\n              (snapshot.knownEntries.map { $0[episode.id] == entered } ?? snapshot.complete),')
 return s


def stable_refresh_session(s):
 # Do not blank counters during ordinary reads. Explicit logout still clears all.
 s=replace(s,'    func refreshPublicationCount() async {\n        publicationCount = nil\n','    func refreshPublicationCount() async {\n')
 s=replace(s,'    func refreshNewsPublicationCount() async {\n        newsPublicationCount = nil\n','    func refreshNewsPublicationCount() async {\n')
 s=replace(s,'        newsPage = nil\n        do {\n            var parts = URLComponents()','        do {\n            var parts = URLComponents()')
 return s

def stable_refresh_dashboard(s):
 s=replace(s,'    @State private var showPU = false','    @State private var refreshing = false\n    @State private var showPU = false')
 s=replace(s,'if feed.isLoading {\n                            ProgressView()','if refreshing || feed.isLoading {\n                            ProgressView()')
 s=replace(s,'.disabled(feed.isLoading)\n                .accessibilityLabel','.disabled(refreshing || feed.isLoading)\n                .accessibilityLabel')
 s=replace(s,'        guard !original.actionBusy else { return }\n        await feed.refresh()','''        guard !refreshing, !original.actionBusy else { return }
        refreshing = true
        defer { refreshing = false }
        await feed.refresh()''')
 return s

def stable_refresh_feed(s):
 # Display confirmed marks during a read; writes still require the live guard.
 s=replace(s,'guard !isCached, canReadSharedMarks else { return .unknown }','guard !isCached, (original.map { $0.authenticated && hasOriginalRanking } ?? canReadSharedMarks) else { return .unknown }')
 s=replace(s,'guard !isCached, canReadSharedMarks else { return nil }','guard !isCached, (original.map { $0.authenticated && hasOriginalRanking } ?? canReadSharedMarks) else { return nil }')
 s=replace(s,'                sharedMarks = nil\n                markNotice = "Comprobando R compartida…"','                markNotice = "Comprobando R compartida…"')
 s=replace(s,'            } catch {\n                invalidateOriginal()\n                markNotice = "R privada no disponible."','''            } catch {
                if original.labMode && original.authenticated {
                    // A transport/cancellation/validation failure is not a logout.
                    // Keep the last complete rows, but prohibit all stale writes.
                    isCached = true
                    checkedAt = nil
                    notice = items.isEmpty ? "No se pudo actualizar Supabase. Pulsa actualizar." :
                        "Actualización no completada · mostrando la última captura."
                    return
                }
                invalidateOriginal()
                markNotice = "R privada no disponible."''')
 s=replace(s,'        if original?.labMode == true { notice = "Conecta con Supabase. Sin respaldo de producción."; return }','''        if original?.labMode == true {
            notice = original?.authenticated == true ? "No se pudo actualizar Supabase. Pulsa actualizar." :
                "Conecta con Supabase para cargar las tendencias."
            return
        }''')
 s=replace(s,'        feed.hasOriginalRanking && !feed.isLoading && !feed.markPending &&','        feed.hasOriginalRanking && !feed.isCached && !feed.isLoading && !feed.markPending &&')
 s=replace(s,'        !feed.isCached && item.status == "explicada" && !item.reInProgress &&','        !feed.isCached && !feed.isLoading && item.status == "explicada" && !item.reInProgress &&')
 s=replace(s,'                Text(feed.isLoading ? "Cargando tendencias…" : "No hay tendencias en este filtro.")','''                Text(feed.isLoading ? "Cargando tendencias…" :
                     (nativeV2 && feed.items.isEmpty ? feed.notice : "No hay tendencias en este filtro."))''')
 s=replace(s,'            } else if feed.isCached {\n                Text(feed.notice)','            } else if feed.isCached && !feed.items.isEmpty {\n                Text(feed.notice)')
 s=replace(s,'        .task {\n            await feed.refreshIfStale(interval: 180)\n            await feed.refreshSharedMarks()\n        }','''        .task {
            // The dashboard owns initial, periodic, and manual refresh in lab.
            if feed.original?.labMode != true {
                await feed.refreshIfStale(interval: 180)
                await feed.refreshSharedMarks()
            }
        }''')
 return s


def editorial_display_feed(s):
 # Optional server-derived short prose. Preserve dossier for publication actions.
 s=replace(s,'    let explanation: String\n    let explainedAt: Date?','    let explanation: String\n    var controlText: String? = nil\n    let explainedAt: Date?')
 s=replace(s,'                explanation: row["explanation"] as? String ?? "",\n                explainedAt:','                explanation: row["explanation"] as? String ?? "",\n                controlText: row["control_text"] as? String,\n                explainedAt:')
 s=replace(s,'Text(item.isExplained ? V2NativeComposer.display(item) : "Todavía no hay explicación de esta revisión.")','''Text(item.reInProgress ? "Reelaboración solicitada." :
                 item.isExplained ? (feed.original?.labMode == true ?
                     (item.controlText ?? "Explicación breve no disponible.") : V2NativeComposer.display(item)) :
                     "Todavía no hay explicación de esta revisión.")''')
 return s


def persistent_read_session(s):
 s=replace(s,'    @Published private(set) var newsLoading = false','''    @Published private(set) var newsLoading = false
    @Published private(set) var newsDataStale = false
    @Published private(set) var publicationDataStale = false
    @Published private(set) var newsPublicationDataStale = false
    @Published private(set) var rankingReadSequence = 0''')
 s=replace(s,'        entries.removeAll()\n        revisions.removeAll()\n        rankingAt = nil\n        rankedAt = nil\n        let (data, _) = try await exchange("/api/state/web-top30.json")','''        // Preserve the last confirmed identity map during the read; fence writes.
        rankedAt = nil
        let (data, _) = try await exchange("/api/state/web-top30.json")''')
 s=replace(s,'        rankedAt = Date()\n        return data','        rankedAt = Date()\n        rankingReadSequence += 1\n        return data')
 s=replace(s,'        } catch { publicationCount = nil; publicationEntries = [] }','        } catch { publicationDataStale = true }')
 s=replace(s,'        } catch { newsPublicationCount = nil; newsPublicationEntries = [] }','        } catch { newsPublicationDataStale = true }')
 s=replace(s,'            publicationEntries = try decodePUEntries(events)\n            publicationCount = count\n        } catch','            publicationEntries = try decodePUEntries(events)\n            publicationCount = count\n            publicationDataStale = false\n        } catch')
 s=replace(s,'            newsPublicationEntries = try decodePUEntries(events)\n            newsPublicationCount = count\n        } catch','            newsPublicationEntries = try decodePUEntries(events)\n            newsPublicationCount = count\n            newsPublicationDataStale = false\n        } catch')
 s=replace(s,'            submitted.insert(key)\n            publicationCount = nil','            submitted.insert(key)\n            publicationDataStale = true')
 s=replace(s,'            publicationEntries = try decodePUEntries(events)\n            publicationCount = count\n            return','            publicationEntries = try decodePUEntries(events)\n            publicationCount = count\n            publicationDataStale = false\n            return')
 s=replace(s,'        publicationEntries = []; newsPublicationEntries = []','        publicationEntries = []; newsPublicationEntries = []\n        publicationDataStale = false; newsPublicationDataStale = false; newsDataStale = false')
 s=replace(s,'            newsPage = value\n        } catch {\n            newsPage = nil\n            newsNotice = "No se pudo consultar la lista privada de Noticias."','''            newsPage = value
            newsDataStale = false
            newsNotice = ""
        } catch {
            newsDataStale = true
            newsNotice = newsPage == nil ? "No se pudo consultar la lista privada de Noticias." :
                "No se pudo actualizar · últimas noticias confirmadas."''')
 s=replace(s,'        guard authenticated, !actionBusy, !newsLoading,\n              let current = newsPage','        guard authenticated, !actionBusy, !newsLoading, !newsDataStale,\n              let current = newsPage')
 return s

def persistent_read_feed(s):
 s=replace(s,'    func markState(_ item: V2TrendRecord, now: Date) -> V2SharedMarkPolicy.Mark {\n','''    private func rankingMarks(_ data: Data, records: [V2TrendRecord]) -> V2SharedMarkPolicy.Snapshot? {
        guard let root = (try? JSONSerialization.jsonObject(with: data)) as? [String:Any],
              let rows = root["items"] as? [[String:Any]], rows.count == 30,
              let stamp = V2TrendFeed.date(root["marks_captured_at"] as? String),
              (-30...120).contains(Date().timeIntervalSince(stamp)) else { return nil }
        var known: [String:Date] = [:]
        var marks: [String:Date] = [:]
        for row in rows {
            guard let id = row["trend_id"] as? String,
                  let entered = V2TrendFeed.date(row["entered_top30_at"] as? String),
                  records.contains(where: { $0.id == id && $0.enteredAt == entered }),
                  let marked = row["marked_red"] as? Bool, entered <= stamp else { continue }
            known[id] = entered
            if marked { marks[id] = entered }
        }
        return .init(capturedAt: stamp, marks: marks, complete: known.count == 30, knownEntries: known)
    }

    func canToggleSharedMark(_ item: V2TrendRecord) -> Bool {
        canReadSharedMarks && !isCached && !markPending && !marksReading &&
        V2SharedMarkPolicy.state(for: episode(item), snapshot: sharedMarks, now: Date()) != .unknown
    }

    func unreviewedText(now: Date) -> String {
        guard items.count == 30 else { return "—/30" }
        let states = items.map { markState($0, now: now) }
        let unmarked = states.filter { $0 == .unmarked }.count
        let unknown = states.filter { $0 == .unknown }.count
        if unknown == 30 { return "—/30" }
        return String(unmarked) + (unknown == 0 ? "" : "+?") + "/30"
    }

    func markState(_ item: V2TrendRecord, now: Date) -> V2SharedMarkPolicy.Mark {
        if let original, original.labMode {
            guard original.authenticated, hasOriginalRanking else { return .unknown }
            // Read-only continuity: never treat a stale display as permission to write.
            return V2SharedMarkPolicy.state(for: episode(item), snapshot: sharedMarks, now: now,
                                             maxAge: .greatestFiniteMagnitude)
        }
''')
 s=replace(s,'        let state = markState(current, now: Date())','        let state = V2SharedMarkPolicy.state(for: episode(current), snapshot: sharedMarks, now: Date())')
 s=replace(s,'                sharedMarks = nil\n                markNotice = "R compartida: respuesta incompleta o caducada."','''                if original?.labMode != true { sharedMarks = nil }
                markNotice = "R: última comprobación conservada; actualización incompleta."''')
 s=replace(s,'            sharedMarks = nil\n            markNotice = "No se pudo verificar R compartida."','''            if original?.labMode != true { sharedMarks = nil }
            markNotice = "R: última comprobación conservada; no se pudo actualizar."''')
 s=replace(s,'                markNotice = "Comprobando R compartida…"\n                notice = "Top 30 oficial de V2."','''                if original.labMode, let snapshot = rankingMarks(top, records: parsed.0) {
                    sharedMarks = snapshot
                    markNotice = snapshot.complete ? "R: estado confirmado." : "R: algunas entradas por confirmar."
                } else {
                    markNotice = "Comprobando R compartida…"
                }
                notice = "Top 30 actualizado."''')
 s=s.replace('!feed.canReadSharedMarks || state == .unknown || feed.markPending','!feed.canToggleSharedMark(item)')
 s=replace(s,'Text("Tend. " + (feed.unreviewedCount(now: context.date).map { String($0) } ?? "—") + "/30")','Text("Tend. " + feed.unreviewedText(now: context.date))')
 return s

def persistent_read_dashboard(s):
 s=replace(s,'counter("Tend. " + (feed.unreviewedCount(now: context.date).map { String($0) } ?? "—") + "/30",','counter("Tend. " + feed.unreviewedText(now: context.date),')
 s=replace(s,'+ " / 24 h") { showPU = true }','+ " / 24 h" + ((news ? original.newsPublicationDataStale : original.publicationDataStale) ? "*" : "")) { showPU = true }')
 s=replace(s,'        await feed.refreshSharedMarks()\n        if original.authenticated {','        if !original.labMode || feed.sharedMarks == nil { await feed.refreshSharedMarks() }\n        if original.authenticated {')
 s=replace(s,'if news || original.newsPage == nil { await original.refreshNews(); await original.refreshNewsPublicationCount() }','if news { await original.refreshNews(); await original.refreshNewsPublicationCount() }')
 return s

def persistent_read_news(s):
 s=replace(s,'            if let result = session.newsPage {\n                Text','            if let result = session.newsPage {\n                if session.newsDataStale { Text(session.newsNotice).font(.caption).foregroundStyle(V2NativeTheme.muted) }\n                Text')
 s=replace(s,'    @State private var unavailable = false\n\n    private var imageIdentity','    @State private var unavailable = false\n    @State private var loadedIdentity: String?\n\n    private var imageIdentity')
 s=replace(s,'[item.id, String(item.revision), String(item.imageAvailable), String(session.authenticated)].joined(separator: ":")','[item.id, String(item.revision), String(item.enteredAt?.timeIntervalSince1970 ?? 0), String(item.imageAvailable), String(session.authenticated)].joined(separator: ":")')
 s=replace(s,'        imageContent.task(id: imageIdentity) {\n            image = nil\n            unavailable = false\n            guard session.authenticated, item.imageAvailable else { return }','''        imageContent.task(id: imageIdentity + ":" + String(session.rankingReadSequence)) {
            if loadedIdentity != imageIdentity {
                image = nil
                unavailable = false
                loadedIdentity = imageIdentity
            }
            guard session.authenticated, item.imageAvailable, image == nil else { return }
            unavailable = false''')
 s=replace(s,'            } catch { unavailable = true }\n        }.onChange','            } catch { if !Task.isCancelled { unavailable = true } }\n        }.onChange')
 return s


def force_radar_session(s):
 s=replace(s,'    func labBulletin(_ selection: [String:Int], requestID: UUID) async throws -> String {','''    func forceRadar(requestID: UUID, start: Bool) async throws -> String {
        guard labMode, authenticated, !actionBusy else { throw Failure.unauthorized }
        let current = generation
        do {
            let state = try await nativeLab.forceRadar(requestID: requestID, start: start)
            guard current == generation, authenticated else { throw Failure.unauthorized }
            return state
        } catch V2SupabaseNativeClient.Failure.unauthorized {
            clear()
            notice = "Sesión Supabase caducada. Conecta de nuevo."
            throw Failure.unauthorized
        }
    }

    func labBulletin(_ selection: [String:Int], requestID: UUID) async throws -> String {''')
 return s

def force_radar_dashboard(s):
 s=replace(s,'    @State private var refreshing = false','''    @State private var refreshing = false
    @State private var forcingRadar = false
    @State private var radarForceID: UUID?
    @State private var radarForceMessage = ""''')
 s=replace(s,'            .overlay(alignment: .bottomTrailing) {\n                Button {','''            .overlay(alignment: .bottomTrailing) {
                VStack(alignment: .trailing, spacing: 6) {
                    if !news && !radarForceMessage.isEmpty {
                        Text(radarForceMessage).font(.caption)
                            .foregroundStyle(V2NativeTheme.text)
                            .padding(8)
                            .background(V2NativeTheme.header, in: RoundedRectangle(cornerRadius: 9))
                            .accessibilityLabel(radarForceMessage)
                    }
                    HStack(spacing: 8) {
                        if !news && original.labMode && original.authenticated {
                            Button {
                                Task { await forceRadar() }
                            } label: {
                                HStack(spacing: 5) {
                                    if forcingRadar { ProgressView().tint(V2NativeTheme.text) }
                                    else { Image(systemName: "bolt.horizontal.circle") }
                                    Text("Forzar radar")
                                }.font(.system(size: 12, weight: .semibold))
                            }
                            .buttonStyle(V2NativeChipStyle())
                            .disabled(forcingRadar || original.actionBusy)
                            .accessibilityHint("Solicita la última captura de tendencias sin esperar a la sincronización normal.")
                        }
                        Button {''')
 s=replace(s,'                .accessibilityLabel(news ? "Actualizar noticias" : "Actualizar tendencias")\n                .padding(12)\n            }','''                .accessibilityLabel(news ? "Actualizar noticias" : "Actualizar tendencias")
                    }
                }.padding(12)
            }''')
 s=replace(s,'            if !authenticated {\n                feed.invalidateOriginal()','''            if !authenticated {
                radarForceID = nil
                radarForceMessage = ""
                feed.invalidateOriginal()''')
 s=replace(s,'    private func refresh() async {','''    private func forceRadar() async {
        guard !forcingRadar, original.authenticated, !original.actionBusy else { return }
        forcingRadar = true
        defer { forcingRadar = false }
        let id = radarForceID ?? UUID()
        radarForceID = id
        radarForceMessage = "Solicitando última captura…"
        do {
            var state = try await original.forceRadar(requestID: id, start: true)
            if state == "busy" {
                radarForceMessage = "Hay otra actualización en curso."
                radarForceID = nil
                return
            }
            for _ in 0..<14 {
                if state != "queued" && state != "busy" { break }
                radarForceMessage = "Radar solicitado · pendiente de servidor."
                try await Task.sleep(for: .seconds(10))
                guard original.authenticated else { return }
                state = try await original.forceRadar(requestID: id, start: false)
            }
            switch state {
            case "imported", "unchanged", "not_modified", "already_checked":
                radarForceID = nil
                while refreshing && original.authenticated && !Task.isCancelled {
                    try await Task.sleep(for: .milliseconds(500))
                }
                await refresh()
                radarForceMessage = state == "imported" ? "Nueva captura recibida." : "Radar comprobado · sin captura nueva."
            case "rate_limited":
                radarForceID = nil
                radarForceMessage = "Límite de refresco temporal alcanzado."
            case "budget_stop":
                radarForceID = nil
                radarForceMessage = "Refresco forzado temporalmente desactivado."
            case "failed", "expired":
                radarForceID = nil
                radarForceMessage = "No se pudo actualizar el radar."
            default:
                radarForceMessage = "Solicitud pendiente · pulsa para comprobarla."
            }
        } catch {
            if original.authenticated {
                radarForceMessage = "Resultado no confirmado · pulsa para comprobarlo."
            }
        }
    }

    private func refresh() async {''')
 return s

def main():
 p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('destination',type=Path);a=p.parse_args()
 src=a.source.resolve();dst=a.destination.resolve()
 if dst.exists() or src==dst or src in dst.parents: raise SystemExit('Destination must be new and outside source.')
 for name,expected in HASHES.items():
  actual=gitsha((src/name).read_bytes())
  if actual!=expected: raise SystemExit(f'Source differs from build 117: {name} ({actual})')
 transforms={'TTActualidad/V2OriginalSession.swift':session,'TTActualidad/V2NativeDashboard.swift':dashboard,'TTActualidad/V2TrendsFallback.swift':fallback,'TTActualidad/V2OriginalNews.swift':news,'TTActualidad/TTActualidadApp.swift':app,'Shared/RefreshLiveCountsIntent.swift':live_intent,'project.yml':project,'TTActualidad/V2SharedMarkPolicy.swift':mark_policy}
 # Validate every replacement before creating the destination.
 changed={name:fn((src/name).read_text()) for name,fn in transforms.items()}
 for name,fn in {'TTActualidad/V2OriginalSession.swift':stable_refresh_session,'TTActualidad/V2NativeDashboard.swift':stable_refresh_dashboard,'TTActualidad/V2TrendsFallback.swift':stable_refresh_feed}.items():
  changed[name]=fn(changed[name])
 changed['TTActualidad/V2TrendsFallback.swift']=editorial_display_feed(changed['TTActualidad/V2TrendsFallback.swift'])
 for name,fn in {'TTActualidad/V2OriginalSession.swift':persistent_read_session,'TTActualidad/V2NativeDashboard.swift':persistent_read_dashboard,'TTActualidad/V2TrendsFallback.swift':persistent_read_feed,'TTActualidad/V2OriginalNews.swift':persistent_read_news}.items():
  changed[name]=fn(changed[name])
 changed['TTActualidad/V2OriginalSession.swift']=force_radar_session(changed['TTActualidad/V2OriginalSession.swift'])
 changed['TTActualidad/V2NativeDashboard.swift']=force_radar_dashboard(changed['TTActualidad/V2NativeDashboard.swift'])
 shutil.copytree(src,dst)
 for name,content in changed.items(): (dst/name).write_text(content)
 shutil.copyfile(Path(__file__).with_name('V2SupabaseNativeClient.swift'),dst/'TTActualidad/V2SupabaseNativeClient.swift')
 print('Replacement source candidate prepared (original bundle ID). Requires full Xcode build and verification before IPA distribution.')

if __name__=='__main__':main()
