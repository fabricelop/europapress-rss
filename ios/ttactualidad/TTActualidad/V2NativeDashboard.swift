import SwiftUI
import UIKit

// Native presentation of the original V2 index.html / styles.css.
// Existing V1 tools remain reachable, separately identified. No new service.
enum V2NativeTheme {
    static func hex(_ rgb: UInt32) -> Color {
        Color(red: Double((rgb >> 16) & 255) / 255,
              green: Double((rgb >> 8) & 255) / 255,
              blue: Double(rgb & 255) / 255)
    }
    static let base = hex(0x090b0f)
    static let text = hex(0xf0f2f5)
    static let muted = hex(0xaab5c5)
    static let border = hex(0x272b33)
    static let header = hex(0x121720)
    static let navigation = hex(0x10141b)
    static func stamp(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "es_ES")
        f.timeZone = TimeZone(identifier: "Europe/Madrid")
        f.dateFormat = "dd/MM HH:mm"
        return f.string(from: date)
    }
}

struct V2NativeChipStyle: ButtonStyle {
    var fill: Color = V2NativeTheme.hex(0x203247)
    var edge: Color = V2NativeTheme.hex(0x54708b)
    var ink: Color = V2NativeTheme.hex(0xf3f6fb)
    var height: CGFloat = 38
    var size: CGFloat = 12
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: size, weight: .bold))
            .foregroundStyle(ink)
            .padding(.horizontal, 7)
            .frame(minHeight: height)
            .background(fill, in: RoundedRectangle(cornerRadius: 8))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(edge))
            .opacity(!enabled ? 0.45 : (configuration.isPressed ? 0.75 : 1))
    }
}

struct V2NativeDashboard: View {
    @StateObject private var original: V2OriginalSession
    @StateObject private var feed: V2TrendsFallbackStore
    @State private var password = ""

    @MainActor init() {
        let session = V2OriginalSession()
        _original = StateObject(wrappedValue: session)
        _feed = StateObject(wrappedValue: V2TrendsFallbackStore(original: session))
    }
    @ObservedObject private var quickActions = HomeQuickActionRouter.shared
    @State private var news = false
    @State private var showBOL = false
    @State private var showPU = false
    @State private var showLegacy = false
    @State private var showInfo = false
    @State private var newsQuery = ""
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        VStack(spacing: 0) {
            header
            tabs
            ScrollView {
                if news {
                    if original.authenticated { V2OriginalNewsPanel(session: original) }
                    else { newsPanel }
                }
                else { V2TrendsFallbackView(feed: feed, nativeV2: true) }
                Color.clear.frame(height: 76)
            }
            .refreshable { await refresh() }
            .overlay(alignment: .bottomTrailing) {
                Button {
                    Task { await refresh() }
                } label: {
                    ZStack {
                        Circle().fill(V2NativeTheme.hex(0x202735))
                        Circle().strokeBorder(V2NativeTheme.hex(0x434e61))
                        if feed.isLoading {
                            ProgressView().tint(V2NativeTheme.text)
                        } else {
                            Text("↻").font(.system(size: 26)).foregroundStyle(V2NativeTheme.text)
                        }
                    }.frame(width: 42, height: 42)
                        .shadow(color: .black.opacity(0.5), radius: 8, y: 3)
                }.buttonStyle(.plain)
                .disabled(feed.isLoading)
                .accessibilityLabel(news ? "Actualizar noticias" : "Actualizar tendencias")
                .padding(12)
            }
        }
        .background(V2NativeTheme.base.ignoresSafeArea())
        .preferredColorScheme(.dark)
        .task {
            await refresh()
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(100))
                guard !Task.isCancelled else { break }
                if original.authenticated && scenePhase == .active {
                    await refresh()
                }
            }
        }
        .onChange(of: news) { _, isNews in
            if isNews && original.authenticated {
                Task { await original.refreshNews(); await original.refreshNewsPublicationCount() }
            }
        }
        .onChange(of: original.authenticated) { _, authenticated in
            if !authenticated {
                feed.invalidateOriginal()
                Task { await feed.refresh() }
            }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active {
                Task {
                    if original.authenticated { await refresh() }
                    else { await feed.refreshIfStale(interval: 180) }
                }
            }
        }
        .onOpenURL { url in
            guard url.scheme == "ttactualidad" else { return }
            if url.host == "listas" { showLegacy = true }
            else { news = url.host == "noticias" }
        }
        .onReceive(quickActions.$request) { request in
            if request != nil { showLegacy = true }
        }
        .sheet(isPresented: $showBOL) {
            V2NativeBulletinSheet(items: feed.items, capturedAt: feed.isCached ? nil : feed.radarAt).preferredColorScheme(.dark)
        }
        .sheet(isPresented: $showPU) {
            VStack(alignment: .leading, spacing: 16) {
                HStack {
                    Text("Publicaciones · últimas 24 horas").font(.headline)
                    Spacer()
                    Button("Cerrar") { showPU = false }
                }
                Text("Registro manual al pulsar PU. No implica una publicación automática.")
                    .font(.subheadline).foregroundStyle(V2NativeTheme.muted)
                Text((news ? original.newsPublicationCount : original.publicationCount).map { "\($0) publicaciones registradas en V2 · últimas 24 horas." } ?? "El contador compartido no está disponible.")
                    .font(.subheadline).foregroundStyle(V2NativeTheme.muted)
                Spacer()
            }.padding(20).background(V2NativeTheme.header)
                .presentationDetents([.medium])
        }
        .sheet(isPresented: $showInfo, onDismiss: {
            password = ""
            if openLegacyAfterInfo { openLegacyAfterInfo = false; showLegacy = true }
        }) {
            VStack(alignment: .leading, spacing: 16) {
                HStack {
                    Text("TTActualidad V2").font(.headline)
                    Spacer()
                    Button("Cerrar") { showInfo = false }
                }
                Text(original.notice)
                    .font(.subheadline).foregroundStyle(V2NativeTheme.muted)
                if original.authenticated {
                    Button("Cerrar sesión privada") {
                        Task {
                            await original.logout()
                            feed.invalidateOriginal()
                            await feed.refresh()
                        }
                    }.buttonStyle(V2NativeChipStyle()).disabled(original.busy)
                } else {
                    Text("Acceso al servidor V2 original. Introduce la misma contraseña de V2 solo desde un entorno autorizado. No se guarda en el iPhone.")
                        .font(.caption).foregroundStyle(V2NativeTheme.muted)
                    Button("Comprobar conexión (sin contraseña)") {
                        Task { await original.checkConnection() }
                    }.buttonStyle(V2NativeChipStyle()).disabled(original.busy)
                    if !original.connectionCheck.isEmpty {
                        Text(original.connectionCheck).font(.caption).textSelection(.enabled)
                            .foregroundStyle(V2NativeTheme.muted)
                    }
                    SecureField("Contraseña de V2", text: $password)
                        .textContentType(.password)
                        .textFieldStyle(.roundedBorder)
                        .autocorrectionDisabled()
                    Button(original.busy ? "Conectando…" : "Conectar con V2") {
                        let entered = password
                        password = ""
                        Task {
                            await original.login(entered)
                            if original.authenticated { await refresh(); showInfo = false }
                        }
                    }.buttonStyle(V2NativeChipStyle())
                    .disabled(original.busy || !(16...256).contains(password.utf16.count))
                }
                Text("R, PU, Noticias, RE-X, REI-IA y visibilidad utilizan el servidor original cuando está disponible. BOL sigue copiando el prompt.")
                    .font(.caption).foregroundStyle(V2NativeTheme.muted)
                Button("Abrir aplicación anterior") {
                    openLegacyAfterInfo = true
                    showInfo = false
                }.buttonStyle(V2NativeChipStyle())
                Spacer()
            }.padding(20).background(V2NativeTheme.header)
                .presentationDetents([.medium])
        }
        .fullScreenCover(isPresented: $showLegacy) {
            VStack(spacing: 0) {
                Button("← Volver a V2") { showLegacy = false }
                    .buttonStyle(.plain).foregroundStyle(V2NativeTheme.text)
                    .frame(maxWidth: .infinity, minHeight: 36)
                    .background(V2NativeTheme.header)
                TTDashboard()
            }
        }
    }

    @State private var openLegacyAfterInfo = false

    private var header: some View {
        HStack(spacing: 6) {
            Button {
                showInfo = true
            } label: {
                Text(news ? (original.newsPage?.observed_at.flatMap { V2TrendFeed.date($0) }.map { "Último barrido · " + V2NativeTheme.stamp($0) } ?? "Noticias") :
                     (feed.radarAt.map { "Radar · " + V2NativeTheme.stamp($0) } ?? "Radar · cargando…"))
                    .font(.system(size: 11))
                    .foregroundStyle(V2NativeTheme.hex(0xb4c3d4))
                    .lineLimit(2)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }.buttonStyle(.plain)
                .accessibilityHint("Información y acceso a la aplicación anterior")
            Button("BOL") { showBOL = true }
                .buttonStyle(V2NativeChipStyle(fill: V2NativeTheme.hex(0x154349),
                                               edge: V2NativeTheme.hex(0x67bec1),
                                               ink: V2NativeTheme.hex(0xc9ffff), height: 33))
            Button("PU · " + ((news ? original.newsPublicationCount : original.publicationCount).map(String.init) ?? "—") + " / 24 h") { showPU = true }
                .buttonStyle(V2NativeChipStyle(fill: V2NativeTheme.hex(0x214439),
                                               edge: V2NativeTheme.hex(0x488e73),
                                               ink: V2NativeTheme.hex(0xb9ffe1), height: 33))
        }
        .padding(.horizontal, 12).frame(minHeight: 51)
        .background(V2NativeTheme.header)
        .overlay(alignment: .bottom) { Rectangle().fill(V2NativeTheme.hex(0x384250)).frame(height: 1) }
    }

    private var tabs: some View {
        HStack(spacing: 4) {
            tab("Tendencias", selected: !news) { news = false }
            tab("Noticias", selected: news) { news = true }
            Spacer(minLength: 2)
            TimelineView(.periodic(from: .now, by: 15)) { context in
                counter("Tend. " + (feed.unreviewedCount(now: context.date).map { String($0) } ?? "—") + "/30",
                        fill: 0x1b3146, edge: 0x487196, ink: 0xc7e8ff)
            }
            counter("Not. " + (original.newsPage.map { String($0.unmarked_since_last_red) } ?? "—"), fill: 0x3a2a18, edge: 0x9b713f, ink: 0xffe5b4)
        }
        .padding(.horizontal, 9).padding(.vertical, 8)
        .background(V2NativeTheme.navigation)
        .overlay(alignment: .bottom) { Rectangle().fill(V2NativeTheme.border).frame(height: 1) }
    }

    private func tab(_ title: String, selected: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title).font(.system(size: 12, weight: .bold))
                .foregroundStyle(V2NativeTheme.hex(selected ? 0xedf5ff : 0xaab7c9))
                .padding(.horizontal, 8).padding(.vertical, 8)
                .background(selected ? V2NativeTheme.hex(0x243348) : Color.clear,
                            in: RoundedRectangle(cornerRadius: 9))
        }.buttonStyle(.plain)
    }

    private func counter(_ text: String, fill: UInt32, edge: UInt32, ink: UInt32) -> some View {
        Text(text).font(.system(size: 10, weight: .heavy)).monospacedDigit()
            .foregroundStyle(V2NativeTheme.hex(ink))
            .padding(.horizontal, 6).padding(.vertical, 6)
            .background(V2NativeTheme.hex(fill), in: Capsule())
            .overlay(Capsule().strokeBorder(V2NativeTheme.hex(edge)))
            .fixedSize(horizontal: true, vertical: false)
    }

    private var newsPanel: some View {
        VStack(alignment: .leading, spacing: 12) {
            TextField("Buscar por titular o fuente…", text: $newsQuery)
                .font(.system(size: 15))
                .padding(13).background(V2NativeTheme.hex(0x131b27), in: RoundedRectangle(cornerRadius: 10))
                .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(V2NativeTheme.hex(0x354358)))
                .disabled(true)
            Text("Noticias del radar verificadas").font(.system(size: 11))
                .foregroundStyle(V2NativeTheme.hex(0x879ab4))
            Text("No se ha podido cargar la lista privada de Noticias de V2. Falta la conexión autorizada al servidor original.")
                .font(.system(size: 14))
                .foregroundStyle(V2NativeTheme.hex(0xffd4da))
                .padding(13).frame(maxWidth: .infinity, alignment: .leading)
                .background(V2NativeTheme.hex(0x3e242a), in: RoundedRectangle(cornerRadius: 10))
            Text("No se mezclan noticias de la aplicación anterior ni se muestran registros cuya supresión no se pueda verificar.")
                .font(.caption).foregroundStyle(V2NativeTheme.muted)
            Button("Abrir aplicación anterior") { showLegacy = true }
                .buttonStyle(V2NativeChipStyle())
        }.padding(12).frame(maxWidth: .infinity, alignment: .leading)
            .background(V2NativeTheme.hex(0x0d1118))
    }

    private func refresh() async {
        guard !original.actionBusy else { return }
        await feed.refresh()
        await feed.refreshSharedMarks()
        if original.authenticated {
            await original.refreshPublicationCount()
            if news || original.newsPage == nil { await original.refreshNews(); await original.refreshNewsPublicationCount() }
        }
    }
}

private struct V2NativeBulletinSheet: View {
    let items: [V2TrendRecord]
    let capturedAt: Date?
    @State private var copied = false
    @Environment(\.dismiss) private var dismiss
    @State private var selection = Set<String>()

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Boletín manual · BOL").font(.system(size: 18, weight: .bold))
                Spacer()
                Button("Cerrar") { dismiss() }.buttonStyle(V2NativeChipStyle())
            }
            Text("Selecciona las tendencias del Top 30 sobre las que quieras preparar noticias. No se publicará nada en X.")
                .font(.system(size: 14)).foregroundStyle(V2NativeTheme.muted)
            Text("Copia la orden y pégala en ChatGPT para investigar las tendencias. No inicia BOL automáticamente ni guarda noticias en V2.")
                .font(.system(size: 13)).foregroundStyle(V2NativeTheme.hex(0xa8e7ec))
            ScrollView {
                LazyVStack(spacing: 5) {
                    ForEach(items) { item in
                        Button {
                            if !selection.insert(item.id).inserted { selection.remove(item.id) }
                        } label: {
                            HStack(spacing: 10) {
                                Image(systemName: selection.contains(item.id) ? "checkmark.square.fill" : "square")
                                    .foregroundStyle(V2NativeTheme.hex(0x4fcbbb))
                                VStack(alignment: .leading, spacing: 3) {
                                    Text("#\(item.rank) · \(item.name)").font(.system(size: 15, weight: .semibold))
                                    Text(item.status == "explicada" ? "Explicada" : "Sin explicación actual")
                                        .font(.system(size: 12)).foregroundStyle(V2NativeTheme.muted)
                                }
                                Spacer()
                            }.padding(10).background(V2NativeTheme.hex(0x1a2b40), in: RoundedRectangle(cornerRadius: 9))
                        }.buttonStyle(.plain)
                    }
                }
            }
            HStack {
                Button("Seleccionar todas") { selection = Set(items.map(\.id)) }
                Button("Quitar selección") { selection.removeAll() }
            }.buttonStyle(V2NativeChipStyle())
            Divider()
            HStack {
                Text("\(selection.count) seleccionadas").font(.caption)
                Spacer()
                Button(copied ? "Copiado ✓" : "Copiar prompt BOL") {
                    guard let prompt = V2MobileBulletinPrompt.build(items: items, selected: selection, capturedAt: capturedAt) else { return }
                    UIPasteboard.general.string = prompt
                    copied = true
                }.buttonStyle(V2NativeChipStyle(fill: V2NativeTheme.hex(0x146357)))
                    .disabled(V2MobileBulletinPrompt.build(items: items, selected: selection, capturedAt: capturedAt) == nil)
            }
            if copied {
                Text("Prompt copiado. Pégalo en un chat nuevo. Las noticias aún no están guardadas.")
                    .font(.caption).foregroundStyle(V2NativeTheme.muted)
            }
            Button("Abrir ChatGPT") {
                if let url = URL(string: "https://chatgpt.com/") { UIApplication.shared.open(url) }
            }.buttonStyle(V2NativeChipStyle())
            Text("Solo puedes copiar una selección de un Top 30 reciente y completo.")
                .font(.caption2).foregroundStyle(V2NativeTheme.muted)
        }.padding(14).background(V2NativeTheme.hex(0x152031))
            .onChange(of: selection) { _, _ in copied = false }
    }
}
