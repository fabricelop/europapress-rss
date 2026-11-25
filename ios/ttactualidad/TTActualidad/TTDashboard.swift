import SwiftUI
import UIKit

// Bulk removal remains available independently of retired trend grouping.
private struct ListasTrendControls: View {
    @EnvironmentObject private var store: EditorialStore
    @EnvironmentObject private var buffer: BufferPublishTracker
    @ObservedObject var github: GitHubEditor
    @Binding var settings: Bool
    @State private var busy = false
    @State private var message = ""
    @State private var confirmRemoveAllTrends = false
    @State private var removeAllRequestID = UUID().uuidString.lowercased()
    @State private var removeAllSelection: [TrendItem] = []
    private var allTrends: [TrendItem] {
        store.snapshot.trendListas.filter {
            $0.inListas && !buffer.hidesFromListas(project: "ttendencias",
                                                   id: $0.editorialID,
                                                   revision: $0.revision)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            Button {
                if github.authenticated {
                    removeAllSelection = allTrends
                    confirmRemoveAllTrends = !removeAllSelection.isEmpty
                } else { settings = true }
            } label: {
                Label("Retirar todas las tendencias (\(allTrends.count))", systemImage: "trash")
                    .font(.system(size: 12, weight: .semibold))
                    .frame(maxWidth: .infinity).padding(.vertical, 11)
                    .foregroundStyle(Color(red: 1, green: 0.78, blue: 0.80))
            }
            .disabled(busy || allTrends.isEmpty)
            .background(TTTheme.red.opacity(0.55), in: RoundedRectangle(cornerRadius: 10))
            .accessibilityHint("Retirar en una sola operación todas las tendencias de Listas como no publicadas")
            if !message.isEmpty { Text(message).font(.caption2).foregroundStyle(TTTheme.muted) }
        }
        .confirmationDialog("¿Retirar todas las tendencias de Listas?",
                            isPresented: $confirmRemoveAllTrends, titleVisibility: .visible) {
            Button("Retirar \(removeAllSelection.count) · No publicadas", role: .destructive) {
                submitRemoveAllTrends()
            }
            Button("Cancelar", role: .cancel) { removeAllSelection = [] }
        } message: {
            Text("Se retirarán todas las \(removeAllSelection.count) tendencias que estaban en Listas al pulsar el botón, sin distinguir color y sin marcar ninguna como publicada en X. No se retirarán noticias. Se conservarán las explicaciones, imágenes y grupos en su historial.")
        }
    }

    private func submitRemoveAllTrends() {
        guard !busy, !removeAllSelection.isEmpty else { return }
        let selected = removeAllSelection
        busy = true
        message = "Comprobando \(selected.count) tendencias en GitHub…"
        Task {
            let result = await github.removeAllTrendsFromListas(
                items: selected, requestID: removeAllRequestID)
            switch result {
            case .verified:
                removeAllRequestID = UUID().uuidString.lowercased()
                removeAllSelection = []
                message = "\(selected.count) tendencias retiradas como no publicadas · verificado en GitHub."
            case .pending:
                message = github.notice
            case .failed:
                // Explicit rejected receipts can be retried with a fresh
                // snapshot; a possibly-running request keeps its same ID.
                removeAllRequestID = UUID().uuidString.lowercased()
                removeAllSelection = []
                message = github.notice
            }
            await store.refreshIfStale(minInterval: 0)
            busy = false
        }
    }

}

// Each counter opens only its own project's confirmed publications.
private struct PublicationSheetRoute: Identifiable {
    let project: String
    var id: String { project }
}

// Designed natively for the iPhone. No web container.
struct TTDashboard: View {
    @EnvironmentObject private var store: EditorialStore
    @StateObject private var v2Trends = V2TrendsFallbackStore()
    @StateObject private var github = GitHubEditor()
    @StateObject private var buffer = BufferPublishTracker.shared
    @ObservedObject private var quickActions = HomeQuickActionRouter.shared
    @State private var quickOverview: TTQuickAction?
    @State private var quickNavigationID = UUID()
    @State private var search = ""
    @State private var showNewStory = false
    @State private var showSettings = false
    @State private var showImageInbox = false
    @State private var showCombinedListas = false
    @State private var publicationSheet: PublicationSheetRoute?
    @State private var requestingEditorialRun = false
    @State private var editorialRunMessage = ""
    // Presentation-only: keep the global request count visible, details opt-in.
    @State private var quotaDetailsExpanded = false

    // Presentation-only overlay. The canonical editorial snapshot is never
    // modified until the exact GitHub closure receipt has been verified.
    private var displayNewsListas: [NewsItem] {
        store.snapshot.news.filter {
            !buffer.hidesFromListas(project: "ttittulares", id: $0.id,
                                    revision: $0.revision)
        }
    }
    private var displayTrendListas: [TrendItem] {
        store.snapshot.trendListas.filter {
            !buffer.hidesFromListas(project: "ttendencias", id: $0.editorialID,
                                    revision: $0.revision)
        }
    }

    var body: some View {
        ZStack {
            TTTheme.base.ignoresSafeArea()
            LinearGradient(colors: [
                Color(red: 0.06, green: 0.23, blue: 0.32).opacity(0.72),
                TTTheme.base], startPoint: .topLeading, endPoint: .center)
                .ignoresSafeArea()
            VStack(spacing: 0) {
                topBar
                topSections
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 14) {
                        if let quickOverview {
                            Text(quickOverview.title)
                                .font(.title2.bold()).foregroundStyle(.white)
                        } else { heading }
                        if quickOverview == nil && !showCombinedListas && store.section == .trends {
                            // V2 is an isolated, GitHub-only read. The legacy
                            // trend snapshot and V1 mutation buttons stay untouched.
                            V2TrendsFallbackView(feed: v2Trends)
                        } else {
                            counters
                            bufferCounters
                            if quickOverview == nil && store.section == .news && !showCombinedListas { sourceCounters }
                            connectedLabel
                            if quickOverview == .pending {
                                PendingOperationsPanel(initiallyExpanded: true).environmentObject(store)
                            } else {
                                PendingOperationsPanel().environmentObject(store)
                            }
                            if store.actionIsError && !store.actionMessage.isEmpty {
                                editorialActionBanner
                            }
                            if quickOverview == .working {
                                quickWorkingContent
                            } else if quickOverview == nil {
                                subTabs
                                if !showCombinedListas &&
                                   ((store.section == .trends && store.trendFilter == .elaboracion) ||
                                    (store.section == .news && store.newsFilter == .elaboracion)) {
                                    editorialRunControl
                                }
                                if showCombinedListas || (store.section == .trends && store.trendFilter == .listas) {
                                    ListasTrendControls(github: github, settings: $showSettings)
                                }
                                if showCombinedListas {
                                    Text("Estas Listas corresponden a la app anterior. El control V2 está en TTendencias.")
                                        .font(.caption2).foregroundStyle(TTTheme.muted)
                                }
                                searchField
                                if showCombinedListas { combinedListasContent }
                                else if store.section == .trends { trendsContent }
                                else { newsContent }
                            }
                        }
                        Color.clear.frame(height: 18)
                    }
                    .padding(.horizontal, 15)
                    .padding(.top, 18)
                }
                .id(quickNavigationID)
            }
        }
        .preferredColorScheme(.dark)
        .environmentObject(buffer)
        // Both Listas and ActivityKit read the SAME live Buffer reservations.
        .onChange(of: buffer.change) { _, _ in
            Task { await store.refreshLiveCountsAfterBufferChange() }
        }
        .task { await buffer.refresh() }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didBecomeActiveNotification)) { _ in
            Task { await buffer.refresh() }
            if store.section == .trends && !showCombinedListas {
                Task { await v2Trends.refreshIfStale() }
            }
        }
        .onReceive(quickActions.$request) { request in
            guard let request else { return }
            openQuickAction(request.action)
            quickActions.consume(request)
        }
        .task { await github.renewOnForeground() }
        // Keep pending receipts reconciled without blocking scrolling or
        // making the user tap refresh after the GitHub workflow finishes.
        .task {
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(60))
                if Task.isCancelled { break }
                let viewingWorking = quickOverview == .working ||
                    (!showCombinedListas &&
                     ((store.section == .news && store.newsFilter == .elaboracion) ||
                      (store.section == .trends && store.trendFilter == .elaboracion)))
                // ActivityKit does not fetch GitHub in the background by itself.
                // Keep counts alive during ANY foreground visit, not only while
                // the editor is viewing an active/working queue.
                guard UIApplication.shared.applicationState == .active else { continue }
                let needsFastProgress = EditorialProgressPolicy.shouldPoll(
                    pendingOrders: store.pendingOperationsCount,
                    newsWorking: store.snapshot.newsElaboracion.count,
                    trendsWorking: store.snapshot.trendsElaboracion.count,
                    viewingWorking: viewingWorking)
                await store.refreshIfStale(minInterval: needsFastProgress ? 45 : 180)
            }
        }
        .onOpenURL { url in
            if url.scheme == "ttactualidad" {
                quickOverview = nil
                showCombinedListas = url.host == "listas"
            }
        }
        .sheet(isPresented: $showNewStory) {
            NewsSubmissionSheet(github: github, onQueued: {
                quickOverview = nil
                showCombinedListas = false
                store.section = .news
                store.newsFilter = .elaboracion
                search = ""
            })
            .environmentObject(store)
            .presentationDetents([.large])
        }
        .sheet(isPresented: $showSettings) {
            GitHubConnectionSheet(github: github).presentationDetents([.medium, .large])
        }
        .sheet(isPresented: $showImageInbox, onDismiss: { Task { await store.refresh(manual: true) } }) {
            ImageApprovalInbox(github: github)
                .environmentObject(store)
                .presentationDetents([.large])
        }
        .sheet(item: $publicationSheet) { selection in
            PublishedHistorySheet(project: selection.project)
                .environmentObject(store)
                .presentationDetents([.medium, .large])
        }
        .onChange(of: store.section) { _, _ in
            search = ""
            UISelectionFeedbackGenerator().selectionChanged()
        }
        .onChange(of: store.listasRemovalScrollRevision) { _, _ in
            // The optimistic Listas removal shortened LazyVStack. A fresh
            // scroll identity returns to the menu without affecting GitHub.
            quickNavigationID = UUID()
        }
    }

    private func openQuickAction(_ action: TTQuickAction) {
        showNewStory = false
        showSettings = false
        showImageInbox = false
        publicationSheet = nil
        showCombinedListas = false
        search = ""
        quickNavigationID = UUID()
        switch action {
        case .news:
            quickOverview = nil
            store.section = .news
            store.newsFilter = .listas
        case .trends:
            quickOverview = nil
            store.section = .trends
            store.trendFilter = .listas
        case .working, .pending:
            quickOverview = action
        }
        Task { await store.refreshIfStale(minInterval: 0) }
    }

    @ViewBuilder private var quickWorkingContent: some View {
        Label("TTiTTulares · \(store.snapshot.newsElaboracion.count)", systemImage: "newspaper")
            .font(.headline).foregroundStyle(TTTheme.teal)
        if store.snapshot.newsElaboracion.isEmpty {
            Text("No hay noticias en elaboración.").font(.caption).foregroundStyle(TTTheme.muted)
        }
        ForEach(store.snapshot.newsElaboracion) { item in
            NewsTile(item: item, github: github, settings: $showSettings)
        }
        Label("TTendencias · \(store.snapshot.trendsElaboracion.count)", systemImage: "chart.bar")
            .font(.headline).foregroundStyle(TTTheme.blue)
        if store.snapshot.trendsElaboracion.isEmpty {
            Text("No hay tendencias en elaboración.").font(.caption).foregroundStyle(TTTheme.muted)
        }
        ForEach(store.snapshot.trendsElaboracion) { item in
            TrendTile(item: item, showRank: item.rank > 0,
                      github: github, settings: $showSettings)
        }
    }

    private var topBar: some View {
        HStack(spacing: 7) {
            ZStack {
                RoundedRectangle(cornerRadius: 12)
                    .fill(TTTheme.teal.opacity(0.16))
                    .overlay(RoundedRectangle(cornerRadius: 12).stroke(TTTheme.teal.opacity(0.5)))
                Image(systemName: "globe.europe.africa.fill")
                    .font(.system(size: 23, weight: .semibold))
                    .foregroundStyle(TTTheme.teal)
            }
            .frame(width: 36, height: 36)
            VStack(alignment: .leading, spacing: 2) {
                Text("TTActualidad")
                    .font(.system(size: 19, weight: .heavy, design: .rounded))
                    .tracking(-0.6)
                    .lineLimit(1)
                    .minimumScaleFactor(0.72)
                    .layoutPriority(1)
                Text("CONTROL EDITORIAL")
                    .font(.system(size: 9, weight: .bold, design: .rounded))
                    .tracking(1.4).foregroundStyle(TTTheme.teal)
                    .lineLimit(1)
            }
            Spacer(minLength: 0)
            Button { showImageInbox = true } label: {
                Image(systemName: "photo.on.rectangle.angled")
                    .foregroundStyle(TTTheme.teal)
                    .font(.system(size: 20))
                    .frame(width: 44, height: 44)
                    .background(TTTheme.panel, in: Circle())
            }
            .accessibilityLabel("Imágenes pendientes")
            Button { showSettings = true } label: {
                Image(systemName: github.authenticated ? "checkmark.shield.fill" : "person.crop.circle.badge.questionmark")
                    .foregroundStyle(github.authenticated ? TTTheme.teal : TTTheme.muted)
                    .font(.system(size: 20))
                    .frame(width: 44, height: 44)
                    .background(TTTheme.panel, in: Circle())
            }
            .accessibilityLabel("Conexión GitHub")
            Button { Task {
                if store.section == .trends && !showCombinedListas {
                    await v2Trends.refresh()
                } else {
                    await store.refresh(manual: true)
                    await buffer.refresh()
                }
            } } label: {
                Group {
                    if store.isManuallyRefreshing || v2Trends.isLoading {
                        ProgressView().tint(TTTheme.teal)
                    } else {
                        Image(systemName: "arrow.clockwise")
                            .font(.system(size: 19, weight: .bold))
                    }
                }
                .frame(width: 44, height: 44)
                .background(TTTheme.panel, in: Circle())
            }
            .tint(TTTheme.teal)
            .disabled(store.isLoading || v2Trends.isLoading)
            .accessibilityLabel("Actualizar")
        }
        .padding(.horizontal, 10)
        .padding(.top, 7)
        .padding(.bottom, 12)
    }

    private var topSections: some View {
        HStack(spacing: 4) {
            tab("TTiTTulares", active: quickOverview == nil && !showCombinedListas && store.section == .news) {
                quickOverview = nil
                showCombinedListas = false; store.section = .news
            }
            tab("TTendencias", active: quickOverview == nil && !showCombinedListas && store.section == .trends) {
                quickOverview = nil
                showCombinedListas = false; store.section = .trends
            }
            tab("Listas", active: showCombinedListas) {
                quickOverview = nil
                showCombinedListas = true
            }
        }
        .padding(5)
        .background(TTTheme.panel, in: RoundedRectangle(cornerRadius: 16))
        .padding(.horizontal, 15)
    }
    private func tab(_ name: String, active: Bool, change: @escaping () -> Void) -> some View {
        Button(action: change) {
            Text(name)
                .font(.system(size: 15, weight: .bold, design: .rounded))
                .frame(maxWidth: .infinity, minHeight: 41)
                .background(active ? Color(red: 0.15, green: 0.31, blue: 0.45) : .clear,
                            in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(active ? TTTheme.teal.opacity(0.55) : .clear))
        }
        .buttonStyle(.plain).foregroundStyle(.white)
    }

    private var heading: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 3) {
                Text(showCombinedListas ? "Listas editoriales" :
                     store.section == .trends ? "Top 30 España" : "Noticias listas")
                    .font(.system(size: showCombinedListas ? 23 : 25,
                                  weight: .bold, design: .rounded))
                    .lineLimit(1).minimumScaleFactor(0.75)
                    .tracking(-0.6)
                Text(showCombinedListas ? "Publica o gestiona todo desde aquí" :
                     store.section == .trends ? "Respaldo V2 · GitHub directo · sin Cloudflare" :
                     "Noticias preparadas para publicar")
                    .font(.caption).foregroundStyle(TTTheme.muted)
            }
            Spacer(minLength: 4)
            if showCombinedListas || store.section == .news {
            TimelineView(.periodic(from: .now, by: 60)) { context in
                HStack(spacing: 4) {
                    if showCombinedListas {
                        published24hChip("TTiT", project: "ttittulares",
                                         at: context.date, compact: true)
                        published24hChip("TTen", project: "ttendencias",
                                         at: context.date, compact: true)
                    } else {
                        published24hChip("24 h publicados",
                                         project: store.section == .news ?
                                                  "ttittulares" : "ttendencias",
                                         at: context.date, compact: false)
                    }
                }
            }
            }
            if store.section == .news && !showCombinedListas {
                Button { showNewStory = true } label: {
                    Label("Noticia", systemImage: "plus")
                        .font(.caption.weight(.bold))
                        .foregroundStyle(TTTheme.base)
                        .padding(.horizontal, 12).padding(.vertical, 10)
                        .background(TTTheme.teal, in: Capsule())
                }
                .accessibilityLabel("Añadir noticia")
            }
        }
    }

    private func published24hChip(_ label: String, project: String, at now: Date,
                                   compact: Bool) -> some View {
        Button {
            publicationSheet = PublicationSheetRoute(project: project)
        } label: {
            VStack(spacing: 1) {
                Text(label)
                    .font(.system(size: compact ? 9 : 8, weight: .bold))
                    .foregroundStyle(TTTheme.muted)
                    .lineLimit(1)
                    .minimumScaleFactor(0.65)
                Text(store.publicationsLast24h(project: project, now: now)
                     .map { String($0) } ?? "—")
                    .font(.system(size: compact ? 17 : 19,
                                  weight: .heavy, design: .rounded))
                    .foregroundStyle(project == "ttittulares" ? TTTheme.teal : TTTheme.blue)
                    .monospacedDigit()
            }
            .frame(width: compact ? 51 : 72, height: 44)
            .background(TTTheme.panel, in: RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10)
                        .stroke((project == "ttittulares" ? TTTheme.teal : TTTheme.blue)
                            .opacity(0.35)))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(label): " +
            (store.publicationsLast24h(project: project, now: now)
                .map { String($0) } ?? "sin datos") +
            " publicaciones en las últimas 24 horas. Toca para ver fecha y hora.")
    }

    private var trendRadarSubtitle: String {
        guard let last = store.snapshot.trendsRadarAt else {
            return "Radar · Aún sin fecha verificable"
        }
        let age = max(0, Date().timeIntervalSince(last))
        let duration = age < 3600 ? "\(Int(age / 60)) min" :
                       "\(Int(age / 3600)) h"
        let reliability = store.snapshot.trendsRadarReliability.lowercased()
        let flag = age > 1800 || ["fallback", "stale", "low"].contains(reliability) ?
                   " · Revisar fiabilidad" : ""
        return "Radar hace \(duration)" + flag
    }

    private var counters: some View {
        HStack(spacing: 9) {
            Button {
                quickOverview = nil
                showCombinedListas = false
                store.section = .news
                store.newsFilter = .listas
                search = ""
                UISelectionFeedbackGenerator().selectionChanged()
            } label: {
                metric(label: "NOTICIAS EN LISTAS", number: displayNewsListas.count,
                       icon: "newspaper.fill", tint: TTTheme.teal)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Abrir noticias en Listas")
            Button {
                quickOverview = nil
                showCombinedListas = false
                store.section = .trends
                store.trendFilter = .listas
                search = ""
                UISelectionFeedbackGenerator().selectionChanged()
            } label: {
                metric(label: "TENDENCIAS EN LISTAS", number: displayTrendListas.count,
                       icon: "chart.bar.fill", tint: TTTheme.blue)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Abrir tendencias en Listas")
        }
    }

    // Independent, confirmed-only totals. They do not replace the existing
    // registered/manual publication chips or their historical detail sheets.
    private var bufferCounters: some View {
        VStack(spacing: 9) {
            HStack(spacing: 9) {
                bufferMetric(account: "ttittulares", tint: TTTheme.teal)
                bufferMetric(account: "ttendenciasesp", tint: TTTheme.blue)
            }
            bufferAPIQuota
        }
    }

    private var bufferAPIQuota: some View {
        VStack(alignment: .leading, spacing: 7) {
            Button {
                withAnimation(.easeInOut(duration: 0.2)) {
                    quotaDetailsExpanded.toggle()
                }
            } label: {
                HStack(spacing: 7) {
                    Label("CUOTA BUFFER API GLOBAL", systemImage: "chart.pie")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(TTTheme.muted)
                        .lineLimit(1)
                        .minimumScaleFactor(0.75)
                        .layoutPriority(1)
                    Spacer(minLength: 2)
                    if let quota = buffer.apiQuota, quota.window_seconds == 2592000,
                       quota.limit > 0 {
                        Text("\(quota.used)/\(quota.limit) solicitudes")
                            .font(.system(size: 11, weight: .bold))
                            .monospacedDigit()
                            .foregroundStyle(.white)
                            .lineLimit(1)
                            .minimumScaleFactor(0.8)
                    } else {
                        Text("— solicitudes")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(TTTheme.muted)
                            .lineLimit(1)
                    }
                    Image(systemName: quotaDetailsExpanded ? "chevron.up" : "chevron.down")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(TTTheme.blue)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Cuota Buffer API global")
            .accessibilityValue(buffer.apiQuota.map {
                "\($0.used) de \($0.limit) solicitudes"
            } ?? "Sin lectura verificada")
            .accessibilityHint(quotaDetailsExpanded ? "Plegar detalles de cuota" : "Desplegar detalles de cuota")
            if quotaDetailsExpanded {
                Text("30 DÍAS MÓVILES")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(TTTheme.muted)
            if let quota = buffer.apiQuota, quota.window_seconds == 2592000,
               quota.limit > 0 {
                let sustainable = Double(quota.limit) / 30.0
                // These are real response-header totals, not daily metrics.
                // In a rolling 30-day window, reset countdown does NOT mean
                // that 30 days of measurements have been collected.
                let observedRate = TTBufferQuotaPolicy.recentRate(buffer.quotaHistory)
                Text("\(quota.used) / \(quota.limit) solicitudes · \(quota.remaining) disponibles")
                    .font(.system(size: 14, weight: .bold))
                    .monospacedDigit()
                ProgressView(value: Double(quota.used), total: Double(quota.limit))
                    .tint(TTTheme.blue)
                Text("Presupuesto medio de referencia: " +
                     sustainable.formatted(.number.precision(.fractionLength(1))) +
                     " solicitudes/día para ambas cuentas.")
                    .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                if let observedRate {
                    Text("Variación neta entre dos lecturas reales: " +
                         String(observedRate.netRequests) + " solicitudes en " +
                         observedRate.days.formatted(.number.precision(.fractionLength(1))) +
                         " días · ritmo observado ≈" +
                         observedRate.netRequestsPerDay.formatted(
                             .number.precision(.fractionLength(1))) +
                         " solicitudes/día.")
                        .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                    if observedRate.netRequestsPerDay > sustainable * 1.1 {
                        Text("Aviso: la variación observada supera el presupuesto " +
                             "medio sostenible de 30 días.")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(.orange)
                    }
                    if let cost = observedRate.observedRequestsPerNewPost {
                        let guidance = Int((sustainable * 0.85 / cost)
                                            .rounded(.down))
                        Text("En este intervalo: " +
                             String(observedRate.newConfirmedPosts) +
                             " publicaciones nuevas confirmadas y ≈" +
                             cost.formatted(.number.precision(.fractionLength(2))) +
                             " solicitudes netas por publicación; referencia " +
                             "prudente ≈" + String(max(0, guidance)) +
                             " publicaciones/día entre ambas cuentas.")
                            .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                    } else {
                        Text("Sin publicaciones confirmadas adicionales entre " +
                             "estas lecturas: no se estima coste por tuit.")
                            .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                    }
                    Text("Las ventanas son móviles: la caducidad de peticiones " +
                         "antiguas puede reducir la variación neta. Esta " +
                         "estimación no impone límites a publicar.")
                        .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                } else {
                    Text("Ritmo aún no medible: faltan dos lecturas comparables " +
                         "separadas por al menos una hora. No se inventa una " +
                         "media a partir de las 30 jornadas de cuota.")
                        .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                }
                if let windows = quota.other_windows {
                    ForEach(windows, id: \.window_seconds) { window in
                        if window.window_seconds == 900 ||
                           window.window_seconds == 86400 {
                            Text((window.window_seconds == 900 ? "15 minutos" : "24 horas") +
                                 ": " + String(window.used) + "/" + String(window.limit) +
                                 " solicitudes · " + String(window.remaining) +
                                 " disponibles en la última lectura.")
                                .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                        }
                    }
                }
                if let observed = ISO8601DateFormatter().date(from: quota.observed_at) {
                    let windowStart = observed.addingTimeInterval(
                        -Double(quota.window_seconds))
                    let nextReset = observed.addingTimeInterval(
                        Double(quota.resets_in_seconds))
                    Text("Ventana en la última lectura: " +
                         windowStart.formatted(date: .abbreviated, time: .shortened) +
                         " → " +
                         observed.formatted(date: .abbreviated, time: .shortened))
                        .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                    Text("Próximo vencimiento indicado por Buffer: " +
                         nextReset.formatted(date: .abbreviated, time: .shortened) +
                         " (no libera toda la cuota de golpe)")
                        .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                    Text("Última lectura real de Buffer: " +
                         observed.formatted(date: .abbreviated, time: .shortened) +
                         ". Los envíos posteriores aún pueden no estar contabilizados.")
                        .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                    if Date().timeIntervalSince(observed) > 6 * 3600 {
                        Text("Datos antiguos: la app no ha recibido una " +
                             "nueva lectura de Buffer en más de seis horas.")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(.orange)
                    }
                }
                Text("Cuota común para ambas cuentas. Las consultas de canales y " +
                     "comprobaciones de publicaciones también consumen solicitudes. " +
                     "El ritmo es estimado, no un recuento exacto de las últimas 24 h.")
                    .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
            } else {
                Text("Cuota aún no verificada. Se mostrará cuando Buffer devuelva sus límites reales.")
                    .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
            }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(TTTheme.panel, in: RoundedRectangle(cornerRadius: 17))
        .overlay(RoundedRectangle(cornerRadius: 17).stroke(TTTheme.blue.opacity(0.23)))
    }

    private func bufferMetric(account: String, tint: Color) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text("DIRECTAS X · @" + account)
                .font(.system(size: 9, weight: .bold))
                .foregroundStyle(TTTheme.muted)
                .lineLimit(1).minimumScaleFactor(0.7)
            HStack(alignment: .firstTextBaseline, spacing: 5) {
                Text(buffer.loaded ? String(buffer.sentLast24Hours(account: account)) : "—")
                    .font(.system(size: 29, weight: .heavy, design: .rounded))
                    .monospacedDigit().foregroundStyle(tint)
                Text("24 h")
                    .font(.system(size: 9)).foregroundStyle(TTTheme.muted)
            }
            Text(buffer.loaded
                 ? "Total: \(buffer.totalSent(account: account)) · Pend.: \(buffer.pending(account: account))"
                 : "Sin datos verificables")
                .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                .lineLimit(1).minimumScaleFactor(0.7)
            if buffer.loaded {
                Text("Últimos 30 días: \(buffer.sentLast30Days(account: account)) publicaciones confirmadas")
                    .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
                    .lineLimit(1).minimumScaleFactor(0.7)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(TTTheme.panel, in: RoundedRectangle(cornerRadius: 17))
        .overlay(RoundedRectangle(cornerRadius: 17).stroke(tint.opacity(0.25)))
        .accessibilityLabel("Publicaciones directas @" + account + ": " +
            (buffer.loaded ? String(buffer.totalSent(account: account)) + " confirmadas" :
             "sin confirmar"))
    }

    private func metric(label: String, number: Int, icon: String, tint: Color) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Label(label, systemImage: icon)
                .font(.system(size: 9, weight: .heavy, design: .rounded))
                .foregroundStyle(TTTheme.muted).lineLimit(1).minimumScaleFactor(0.7)
            Text(String(number))
                .font(.system(size: 34, weight: .heavy, design: .rounded))
                .monospacedDigit().foregroundStyle(tint)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(TTTheme.panel, in: RoundedRectangle(cornerRadius: 17))
        .overlay(RoundedRectangle(cornerRadius: 17).stroke(tint.opacity(0.35)))
    }

    private func signedDelta(_ delta: Int?) -> String {
        guard let delta else { return "(—)" }
        return "(" + (delta > 0 ? "+" : "") + String(delta) + ")"
    }

    private var sourceCounters: some View {
        HStack(spacing: 12) {
            Label("1 fuente", systemImage: "dot.radiowaves.left.and.right")
                .foregroundStyle(TTTheme.muted)
            Text(store.snapshot.oneSourceCount.map(String.init) ?? "—")
                .fontWeight(.bold).monospacedDigit()
            Text(signedDelta(store.snapshot.oneSourceDelta))
                .foregroundStyle(TTTheme.teal)
            Spacer(minLength: 5)
            Text("2 fuentes").foregroundStyle(TTTheme.muted)
            Text(store.snapshot.twoSourceCount.map(String.init) ?? "—")
                .fontWeight(.bold).monospacedDigit()
            Text(signedDelta(store.snapshot.twoSourceDelta))
                .foregroundStyle(TTTheme.teal)
        }
        .font(.system(size: 11, weight: .medium))
        .minimumScaleFactor(0.7).lineLimit(1)
        .padding(.horizontal, 11).padding(.vertical, 10)
        .background(TTTheme.panel, in: RoundedRectangle(cornerRadius: 11))
        .accessibilityLabel("Radar: noticias con una fuente y dos fuentes, variación respecto al radar anterior")
    }

    private var editorialActionBanner: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: store.actionIsError ?
                  "exclamationmark.triangle.fill" : "arrow.triangle.2.circlepath.circle.fill")
                .font(.system(size: 14))
                .foregroundStyle(store.actionIsError ? Color.orange : TTTheme.teal)
            Text(store.actionMessage)
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(Color.white.opacity(0.9))
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 11)
        .background(TTTheme.cardInterior, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(TTTheme.cardBorder, lineWidth: 1.5))
    }

    private var connectedLabel: some View {
        HStack(spacing: 5) {
            Image(systemName: store.snapshot.partial ?
                  "exclamationmark.triangle.fill" : "clock")
                .foregroundStyle(store.snapshot.partial ? .orange : TTTheme.muted)
            Text(store.snapshot.partial ? "Últimos datos guardados" : "Última actualización")
            Spacer(minLength: 2)
            if let checked = store.snapshot.updatedAt {
                Text(checked, format: .dateTime.day().month().hour().minute())
            } else {
                Text("Pendiente")
            }
        }
        .font(.system(size: 10)).foregroundStyle(TTTheme.muted)
        .lineLimit(1).minimumScaleFactor(0.8)
    }

    // Every filter remains visible: two rows, no horizontal swipe navigation.
    // Long labels can wrap; compact counts remain legible on small phones.
    private var subTabs: some View {
        Group {
            if !showCombinedListas {
                if store.section == .trends {
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(minimum: 0), spacing: 5),
                                             count: 3), spacing: 5) {
                        filterChip("Top 30", store.snapshot.top30.count,
                                   store.trendFilter == .top) { store.trendFilter = .top }
                        filterChip("Listas", displayTrendListas.count,
                                   store.trendFilter == .listas) { store.trendFilter = .listas }
                        filterChip("En elaboración", store.snapshot.trendsElaboracion.count,
                                   store.trendFilter == .elaboracion) { store.trendFilter = .elaboracion }
                        filterChip("Recientes", filteredTrends(.recientes).count,
                                   store.trendFilter == .recientes) { store.trendFilter = .recientes }
                        filterChip("Pendientes", filteredTrends(.pendientes).count,
                                   store.trendFilter == .pendientes) { store.trendFilter = .pendientes }
                        filterChip("Antiguas", filteredTrends(.antiguas).count,
                                   store.trendFilter == .antiguas) { store.trendFilter = .antiguas }
                    }
                } else {
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(minimum: 0), spacing: 5),
                                             count: 3), spacing: 5) {
                        filterChip("Listas", displayNewsListas.count,
                                   store.newsFilter == .listas) { store.newsFilter = .listas }
                        filterChip("En elaboración", store.snapshot.newsElaboracion.count,
                                   store.newsFilter == .elaboracion) { store.newsFilter = .elaboracion }
                        filterChip("Revisión", store.snapshot.newsRevision.count,
                                   store.newsFilter == .revision) { store.newsFilter = .revision }
                        filterChip("Creciendo", store.snapshot.newsCreciendo.count,
                                   store.newsFilter == .creciendo) { store.newsFilter = .creciendo }
                        filterChip("Tremending", store.snapshot.newsTremending.count,
                                   store.newsFilter == .tremending) { store.newsFilter = .tremending }
                    }
                }
            }
        }
    }

    // An explicit manual run of the existing dedicated PC/Work editorial
    // queue. Creating the trigger does NOT imply that any item is finished.
    private var editorialRunControl: some View {
        let project = store.section == .trends ? "ttendencias" : "ttittulares"
        let count = store.section == .trends ?
            store.snapshot.trendsElaboracion.count : store.snapshot.newsElaboracion.count
        return VStack(alignment: .leading, spacing: 5) {
            Button {
                guard github.authenticated else {
                    showSettings = true
                    return
                }
                guard !requestingEditorialRun else { return }
                requestingEditorialRun = true
                editorialRunMessage = "Comprobando qué sigue en elaboración…"
                Task {
                    // The visible count may predate a completed editorial run.
                    // Read main before creating a new command for that count.
                    await store.refreshForEditorialRequest()
                    let currentCount = project == "ttittulares" ?
                        store.snapshot.newsElaboracion.count : store.snapshot.trendsElaboracion.count
                    guard currentCount > 0 else {
                        editorialRunMessage = store.editorialReadFreshness[project] == true ?
                            "Actualizado: no quedan entradas en elaboración. Consulta Listas." :
                            "No se pudo comprobar la cola actual. Se conserva la última lectura; pulsa Actualizar antes de reintentar."
                        requestingEditorialRun = false
                        return
                    }
                    editorialRunMessage = "Registrando petición para \(currentCount) entradas…"
                    let result = await github.requestEditorialRun(project: project)
                    let requestNotice = github.notice
                    await store.refreshForEditorialRequest()
                    let remaining = project == "ttittulares" ?
                        store.snapshot.newsElaboracion.count : store.snapshot.trendsElaboracion.count
                    switch result {
                    case .verified: editorialRunMessage = remaining == 0 && store.editorialReadFreshness[project] == true ?
                        "Actualizado: ya no quedan entradas en elaboración. Consulta Listas." :
                        requestNotice + " Última lectura: \(remaining) en elaboración; la vista se consulta automáticamente cada minuto mientras la app está abierta."
                    case .pending: editorialRunMessage =
                        "Solicitud todavía sin confirmar. " + requestNotice
                    case .failed: editorialRunMessage =
                        "No se ha podido verificar la solicitud. " + requestNotice
                    }
                    requestingEditorialRun = false
                }
            } label: {
                HStack(spacing: 7) {
                    Image(systemName: "play.circle.fill")
                    Text("Solicitar procesamiento de \(count) en elaboración")
                    Spacer(minLength: 3)
                    if requestingEditorialRun { ProgressView().tint(TTTheme.teal) }
                }
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(TTTheme.teal)
                .padding(.horizontal, 13)
                .frame(minHeight: 44)
                .background(TTTheme.panel, in: RoundedRectangle(cornerRadius: 11))
            }
            .buttonStyle(.plain)
            .disabled(requestingEditorialRun || count == 0)
            if !editorialRunMessage.isEmpty {
                Text(editorialRunMessage)
                    .font(.system(size: 10))
                    .foregroundStyle(TTTheme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text("El botón comprueba la cola y solicita al editor del PC que la procese. La lista se actualiza automáticamente cada minuto mientras la app está abierta; registrar la petición no significa que la redacción haya terminado.")
                .font(.system(size: 10))
                .foregroundStyle(TTTheme.muted)
        }
    }

    private func filterChip(_ name: String, _ count: Int, _ active: Bool,
                            onTap: @escaping () -> Void) -> some View {
        Button {
            onTap()
            UISelectionFeedbackGenerator().selectionChanged()
        } label: {
            VStack(spacing: 2) {
                Text(name)
                    .font(.system(size: 9, weight: .semibold))
                    .lineLimit(2)
                    .minimumScaleFactor(0.75)
                    .multilineTextAlignment(.center)
                    .frame(height: 24, alignment: .center)
                    .frame(maxWidth: .infinity)
                Text(String(count))
                    .font(.system(size: 13, weight: .heavy, design: .rounded))
                    .monospacedDigit()
                    .foregroundStyle(active ? TTTheme.teal : TTTheme.muted)
            }
            .foregroundStyle(.white)
            .padding(.horizontal, 2).padding(.vertical, 5)
            .frame(maxWidth: .infinity)
            .background(active ? TTTheme.teal.opacity(0.17) : TTTheme.panel,
                        in: RoundedRectangle(cornerRadius: 9))
            .overlay(RoundedRectangle(cornerRadius: 9)
                        .stroke(active ? TTTheme.teal.opacity(0.7) :
                                TTTheme.cardBorder, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(name): \(count)")
    }

    private var searchField: some View {
        HStack(spacing: 9) {
            Image(systemName: "magnifyingglass").foregroundStyle(TTTheme.muted)
            TextField(showCombinedListas ? "Buscar en Listas..." :
                      store.section == .news ? "Buscar noticia..." : "Buscar tendencia...",
                      text: $search)
                .font(.system(size: 15))
                .textInputAutocapitalization(.never).autocorrectionDisabled()
            if !search.isEmpty {
                Button { search = "" } label: { Image(systemName: "xmark.circle.fill") }
                    .foregroundStyle(TTTheme.muted)
            }
            Divider().frame(height: 18)
            Button { Task { await store.refresh(manual: true) } } label: {
                Image(systemName: "arrow.clockwise")
            }
            .foregroundStyle(TTTheme.teal)
            .accessibilityLabel("Actualizar datos desde GitHub")
        }
        .padding(.horizontal, 13).padding(.vertical, 12)
        .background(TTTheme.panel, in: RoundedRectangle(cornerRadius: 12))
    }

    private var combinedListasContent: some View {
        VStack(alignment: .leading, spacing: 13) {
            HStack {
                Label("TTiTTulares", systemImage: "newspaper.fill")
                    .font(.headline).foregroundStyle(TTTheme.teal)
                Spacer()
                Text(String(displayNewsListas.count))
                    .font(.headline.monospacedDigit()).foregroundStyle(TTTheme.teal)
            }
            // Combined Listas can contain hundreds of news cards. Building
            // them eagerly inside a VStack makes tab navigation stutter.
            LazyVStack(spacing: 5) {
                ForEach(displayNewsListas.filter {
                    search.isEmpty || $0.title.localizedCaseInsensitiveContains(search)
                }) { story in
                    NewsTile(item: story, github: github, settings: $showSettings)
                }
            }
            HStack {
                Label("TTendencias", systemImage: "chart.bar.fill")
                    .font(.headline).foregroundStyle(TTTheme.blue)
                Spacer()
                Text(String(displayTrendListas.count))
                    .font(.headline.monospacedDigit()).foregroundStyle(TTTheme.blue)
            }
            .padding(.top, 8)
            LazyVStack(spacing: 5) {
                ForEach(displayTrendListas.filter {
                    search.isEmpty || $0.name.localizedCaseInsensitiveContains(search)
                }) { item in
                    TrendTile(item: item, showRank: item.rank > 0,
                              github: github, settings: $showSettings)
                }
            }
            if displayNewsListas.isEmpty && displayTrendListas.isEmpty {
                emptyNotice("No hay elementos en Listas")
            }
        }
    }

    @ViewBuilder private var newsContent: some View {
        let category: [NewsItem] = {
            switch store.newsFilter {
            case .listas: return displayNewsListas
            case .elaboracion: return store.snapshot.newsElaboracion
            case .revision: return store.snapshot.newsRevision
            case .creciendo: return store.snapshot.newsCreciendo
            case .tremending: return store.snapshot.newsTremending
            }
        }()
        let visible = category.filter {
            search.isEmpty || $0.title.localizedCaseInsensitiveContains(search)
                || $0.text.localizedCaseInsensitiveContains(search)
        }
        if visible.isEmpty { emptyNotice("No hay noticias en Listas") }
        ForEach(visible) { story in
            NewsTile(item: story, github: github, settings: $showSettings)
        }
    }

    private func filteredTrends(_ filter: TrendFilter) -> [TrendItem] {
        let items = store.snapshot.top30
        switch filter {
        case .top: return items
        case .listas: return displayTrendListas
        case .elaboracion: return store.snapshot.trendsElaboracion
        case .recientes:
            return items.filter { $0.lastExplained.map {
                Date().timeIntervalSince($0) >= 0 && Date().timeIntervalSince($0) < 12 * 3600
            } ?? false }
        case .pendientes:
            // Failed investigations remain findable even after leaving Top 30.
            var names = Set<String>()
            return (items.filter { $0.explanation.isEmpty } +
                    store.snapshot.unexplainedTrends)
                .filter { store.showInPendientes($0) }
                .filter {
                    names.insert($0.name.folding(options: [.caseInsensitive, .diacriticInsensitive],
                                                 locale: .current)).inserted
                }
        case .antiguas: return items.filter { $0.ageBand() == 3 }
        }
    }

    @ViewBuilder private var trendsContent: some View {
        let category = filteredTrends(store.trendFilter)
        let visible = category.filter {
                search.isEmpty || $0.name.localizedCaseInsensitiveContains(search)
                    || $0.explanation.localizedCaseInsensitiveContains(search)
            }
        if visible.isEmpty { emptyNotice("No hay tendencias para mostrar") }
        LazyVStack(spacing: 5) {
            ForEach(visible) { item in
                TrendTile(item: item, showRank: item.rank > 0,
                          github: github, settings: $showSettings)
            }
        }
    }
    private func emptyNotice(_ label: String) -> some View {
        VStack(spacing: 9) {
            Image(systemName: "tray").font(.largeTitle).foregroundStyle(TTTheme.muted)
            Text(label).font(.headline)
            Text("Pulsa el botón de actualizar arriba para comprobar las novedades.")
                .font(.caption).foregroundStyle(TTTheme.muted)
        }
        .frame(maxWidth: .infinity).padding(24)
        .background(TTTheme.panel, in: RoundedRectangle(cornerRadius: 16))
    }
}

// Compact by default. Expand only the chosen story: no long headlines
// force all other stories off screen, and no editorial buttons are removed.
private struct NewsTile: View {
    @EnvironmentObject private var store: EditorialStore
    let item: NewsItem
    @ObservedObject var github: GitHubEditor
    @Binding var settings: Bool
    @State private var expanded = false

    private var accent: Color {
        switch item.status {
        case "LISTA": return TTTheme.teal
        case "REVISIÓN": return .orange
        case "CRECIENDO": return TTTheme.blue
        default: return TTTheme.muted
        }
    }

    @ViewBuilder
    private func newsPhoto(_ url: URL, label: String) -> some View {
        VStack(spacing: 4) {
            AsyncImage(url: url) { phase in
                switch phase {
                case .success(let image):
                    image.resizable().scaledToFit()
                        .frame(maxWidth: .infinity)
                case .failure:
                    RoundedRectangle(cornerRadius: 10).fill(TTTheme.cardInterior)
                        .frame(height: 150)
                        .overlay(Image(systemName: "exclamationmark.triangle"))
                default:
                    RoundedRectangle(cornerRadius: 10).fill(TTTheme.cardInterior)
                        .frame(height: 150)
                        .overlay(ProgressView().tint(TTTheme.teal))
                }
            }
            .frame(maxWidth: .infinity)
            .clipShape(RoundedRectangle(cornerRadius: 10))
            Text(label)
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(TTTheme.muted)
        }
    }

    var body: some View {
        DisclosureGroup(isExpanded: $expanded) {
            VStack(alignment: .leading, spacing: 12) {
                HStack(spacing: 9) {
                    Label(item.status, systemImage: item.status == "LISTA" ?
                          "checkmark.seal.fill" : "clock.arrow.circlepath")
                        .foregroundStyle(accent)
                    if item.sources > 0 {
                        Label("\(item.sources) fuentes", systemImage: "link")
                            .foregroundStyle(TTTheme.muted)
                    }
                    Spacer(minLength: 0)
                    if let date = item.publishedAt {
                        Text(date, format: .dateTime.day().month().hour().minute())
                            .foregroundStyle(TTTheme.muted)
                    }
                }
                .font(.system(size: 10, weight: .semibold))
                // If both exist, display BOTH the verified AI artwork and the
                // archive photograph. Neither displaces the other.
                if item.siteImageURL != nil || item.imageURL != nil {
                    // Both originals remain visible, stacked within the card.
                    // Never force two full-size photos into a narrow iPhone HStack.
                    VStack(alignment: .center, spacing: 12) {
                        if let ai = item.siteImageURL {
                            newsPhoto(ai, label: "Imagen IA")
                        }
                        if let archive = item.imageURL, archive != item.siteImageURL {
                            newsPhoto(archive, label: "Fotografía de archivo")
                        }
                    }
                    .frame(maxWidth: .infinity)
                } else {
                    Label("Sin imagen disponible", systemImage: "photo")
                        .font(.caption2).foregroundStyle(TTTheme.muted)
                }
                Text(item.factual.isEmpty ?
                     (item.text.isEmpty ? "Pendiente de explicación editorial." : item.text) :
                     item.factual)
                    .font(.system(size: 14)).lineSpacing(3)
                    .foregroundStyle(Color.white.opacity(0.88))
                    .textSelection(.enabled)
                if !item.closer.isEmpty {
                    Text(item.closer)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(Color(red: 1, green: 0.80, blue: 0.55))
                }
                Rectangle().fill(Color.white.opacity(0.09)).frame(height: 1)
                EditorialActions(news: item, github: github, showSettings: $settings)
            }
            .padding(.top, 13)
        } label: {
            HStack(alignment: .top, spacing: 9) {
                RoundedRectangle(cornerRadius: 2)
                    .fill(accent)
                    .frame(width: 3, height: 33)
                Text(item.title)
                    .font(.system(size: expanded ? 16 : 14,
                                  weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)
                    .lineLimit(expanded ? nil : 2)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if item.siteImageURL != nil && !item.siteImageSHA256.isEmpty {
                    // Same verified-AI indicator already used on trend cards.
                    Image(systemName: "sparkles")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(TTTheme.teal)
                        .accessibilityLabel("Imagen IA verificada")
                } else if item.imageURL != nil {
                    // Archive photos are images, but must not be labelled IA.
                    Image(systemName: "photo")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(TTTheme.muted)
                        .accessibilityLabel("Fotografía de archivo")
                }
            }
            .frame(minHeight: 36)
        }
        .tint(TTTheme.muted)
        .padding(.horizontal, 13).padding(.vertical, 11)
        .background(
            LinearGradient(colors: [TTTheme.cardHighlight.opacity(0.7),
                                    TTTheme.cardInterior],
                           startPoint: .topLeading, endPoint: .bottomTrailing),
            in: RoundedRectangle(cornerRadius: 14)
        )
        .overlay(RoundedRectangle(cornerRadius: 14)
                    .stroke(TTTheme.cardBorder, lineWidth: 1.8))
        .shadow(color: .black.opacity(0.18), radius: 8, y: 3)
        .onChange(of: expanded) { _, value in
            if value { store.markNewsReviewed(item.id) }
        }
    }
}

private struct TrendTile: View {
    @EnvironmentObject private var store: EditorialStore
    let item: TrendItem
    let showRank: Bool
    @ObservedObject var github: GitHubEditor
    @Binding var settings: Bool
    @State private var expanded = false
    @State private var savingImportance = false
    @State private var importanceError = ""
    private var important: Bool { store.isImportantTrend(item.name) }
    // Saturated hues are exclusive to the rank plate. The rest of the card
    // retains its original dark surface to prioritize text legibility.
    private var rankColor: Color {
        if important { return .red }
        switch item.ageBand() {
        case 1: return Color(red: 0.06, green: 0.80, blue: 0.52) // green
        case 2: return Color(red: 1.00, green: 0.77, blue: 0.14) // yellow
        case 3: return Color(red: 0.95, green: 0.22, blue: 0.34) // red
        default: return Color(red: 0.20, green: 0.52, blue: 0.98) // blue
        }
    }

    private var rankTextColor: Color {
        !important && item.ageBand() == 2 ? TTTheme.base : .white
    }

    // The vivid left rank keeps its saturation; the card itself is a dark,
    // desaturated tint of the same hue (as in the original compact design).
    private var softCardColor: Color {
        if important { return Color(red: 0.40, green: 0.075, blue: 0.11) }
        switch item.ageBand() {
        case 1: return Color(red: 0.105, green: 0.235, blue: 0.285) // subtle green
        case 2: return Color(red: 0.240, green: 0.222, blue: 0.235) // subtle yellow
        case 3: return Color(red: 0.235, green: 0.158, blue: 0.247) // subtle red
        default: return Color(red: 0.150, green: 0.200, blue: 0.310) // subtle blue
        }
    }

    private var shortStatus: String {
        switch item.status {
        case "EN ELABORACIÓN": return "ELAB."
        case "PREPARACIÓN MANUAL": return "MANUAL"
        case "EXPLICADA": return "EXPL."
        case "AGRUPADA", "CONJUNTA": return "EXPL."
        case "PENDIENTE": return "PEND."
        case "SIN EXPLICACIÓN": return "PISTAS"
        default: return item.status
        }
    }

    private var movementLabel: String {
        if store.radarNewNames.contains(item.name), let entered = item.enteredAt, Date().timeIntervalSince(entered) >= 0, Date().timeIntervalSince(entered) < 3600 { return "NUEVA" }
        // The radar aggregator's own "new" status can mean uncorroborated
        // ranking history, not first occurrence. Do not mislabel it as new.
        if item.movement == "new" { return "—" }
        if item.rankDelta > 0 { return "↑\(item.rankDelta)" }
        if item.rankDelta < 0 { return "↓\(abs(item.rankDelta))" }
        return item.movement == "flat" ? "↔0" : "—"
    }

    private var movementColor: Color {
        if movementLabel == "NUEVA" { return TTTheme.blue }
        if item.rankDelta > 0 { return TTTheme.teal }
        if item.rankDelta < 0 { return Color(red: 1, green: 0.65, blue: 0.45) }
        return TTTheme.muted
    }

    var body: some View {
        DisclosureGroup(isExpanded: $expanded) {
            VStack(alignment: .leading, spacing: 11) {
                HStack {
                    Text(item.status == "AGRUPADA" || item.status == "CONJUNTA" ? "EXPLICADA" : item.status)
                        .font(.caption2.weight(.semibold)).foregroundStyle(rankColor)
                    Spacer()
                    if let date = item.lastExplained {
                        Text(date, format: .dateTime.day().month().hour().minute())
                            .font(.caption2).foregroundStyle(TTTheme.muted)
                    }
                }
                if let checked = item.lastReviewed {
                    HStack(spacing: 4) {
                        Text(item.reviewOutcome == "unchanged" ? "Revisada · sin novedades" :
                             item.reviewOutcome == "unverified" ? "Revisión sin verificar" : "Revisada · actualización creada")
                        Text(checked, format: .dateTime.day().month().hour().minute())
                    }.font(.caption2).foregroundStyle(TTTheme.muted)
                    if item.reviewOutcome == "unverified" && !item.reviewReason.isEmpty {
                        Text(item.reviewReason).font(.caption2).foregroundStyle(.orange)
                    }
                }
                if item.explanation.isEmpty {
                    Text(item.problemReason.isEmpty ? "Aún no hay explicación editorial." :
                         "Sin explicación verificada: " + item.problemReason)
                        .font(.subheadline).foregroundStyle(TTTheme.muted)
                        .textSelection(.enabled)
                } else {
                    Text(item.explanation)
                        .font(.system(size: 14)).lineSpacing(3)
                        .foregroundStyle(Color.white.opacity(0.9))
                        .textSelection(.enabled)
                }
                TrendSiteOrArchiveImage(aiURL: item.siteImageURL,
                                        archiveURL: item.imageURL)
                if showRank && store.snapshot.top30.contains(where: { TrendImportance.key($0.name) == TrendImportance.key(item.name) }) {
                    Button {
                        guard github.authenticated else { settings = true; return }
                        let selected = !important
                        savingImportance = true
                        importanceError = ""
                        Task {
                            if await github.setTrendImportance(name: item.name, important: selected) {
                                store.confirmTrendImportance(name: item.name, important: selected)
                            } else { importanceError = github.notice }
                            savingImportance = false
                        }
                    } label: {
                        HStack(spacing: 6) {
                            if savingImportance { ProgressView().tint(.white) }
                            Image(systemName: important ? "exclamationmark.circle.fill" : "exclamationmark.circle")
                            Text(important ? "Quitar Importante" : "Importante")
                        }
                    }
                    .buttonStyle(.borderedProminent).tint(.red)
                    .disabled(savingImportance)
                    .accessibilityHint("Marca o desmarca esta tendencia en la APP y en la web")
                    if !importanceError.isEmpty {
                        Text(importanceError).font(.caption).foregroundStyle(.orange)
                    }
                }
                EditorialActions(trend: item, github: github, showSettings: $settings)
            }
            .padding(.top, 12)
            .padding(.horizontal, 9)
            .padding(.bottom, 5)
        } label: {
            HStack(spacing: 7) {
                if showRank {
                    Text("#\(item.rank)")
                        .font(.system(size: 12, weight: .heavy, design: .rounded))
                        .foregroundStyle(rankTextColor)
                        .monospacedDigit()
                        .frame(width: 38, height: 31)
                        .background(rankColor, in: RoundedRectangle(cornerRadius: 8))
                        .padding(.leading, 5)
                        .accessibilityLabel("Posición \(item.rank)")
                } else {
                    RoundedRectangle(cornerRadius: 2)
                        .fill(rankColor)
                        .frame(width: 4, height: 28)
                        .padding(.leading, 8)
                }
                VStack(alignment: .leading, spacing: 1) {
                    Text(item.name)
                        .font(.system(size: 13, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white)
                        .lineLimit(1).minimumScaleFactor(0.76)
                    if item.inListas, let prior = item.previousListasAt {
                        Text("Anterior en Listas: " + prior.formatted(.dateTime.day().month().year().hour().minute()))
                            .font(.system(size: 9))
                            .foregroundStyle(TTTheme.muted)
                            .lineLimit(2)
                    }
                    if important {
                        Text("Importante")
                            .font(.system(size: 10, weight: .bold)).foregroundStyle(.white)
                            .padding(.horizontal, 5).padding(.vertical, 2)
                            .background(.red, in: RoundedRectangle(cornerRadius: 4))
                    }
                    if item.isCovered || item.isJointGroup {
                        Text("Agrupada")
                            .font(.system(size: 9, weight: .medium))
                            .foregroundStyle(TTTheme.muted)
                            .accessibilityLabel("Tendencia agrupada")
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)

                if showRank {
                    Text(movementLabel)
                        .font(.system(size: 10, weight: .heavy, design: .rounded))
                        .monospacedDigit()
                        .foregroundStyle(movementColor)
                        .lineLimit(1)
                        .frame(minWidth: 25, alignment: .trailing)
                        .accessibilityLabel("Movimiento en el ranking: " + movementLabel)
                }

                if item.siteImageURL != nil && !item.siteImageSHA256.isEmpty {
                    Image(systemName: "sparkles")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(TTTheme.teal)
                        .accessibilityLabel("Imagen IA verificada")
                }

                Text(shortStatus)
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(TTTheme.teal)
                    .lineLimit(1)
                    .frame(width: 39, alignment: .trailing)

                if let date = item.lastExplained {
                    Text(date, format: .dateTime.hour().minute())
                        .font(.system(size: 9, weight: .medium, design: .rounded))
                        .monospacedDigit()
                        .foregroundStyle(TTTheme.muted)
                        .frame(width: 32, alignment: .trailing)
                }
            }
            .frame(minHeight: 32)
        }
        .tint(TTTheme.muted)
        .padding(.horizontal, 5)
        .padding(.vertical, 3)
        .background(
            LinearGradient(colors: [softCardColor, TTTheme.cardInterior],
                           startPoint: .leading, endPoint: .trailing),
            in: RoundedRectangle(cornerRadius: 10)
        )
        .overlay(RoundedRectangle(cornerRadius: 10)
                    .stroke(important ? Color.red : TTTheme.cardBorder, lineWidth: 1.8))
        .onChange(of: expanded) { _, value in
            if value { store.markTrendReviewed(item.name) }
        }
    }
}


private struct TrendSiteOrArchiveImage: View {
    let aiURL: URL?
    let archiveURL: URL?

    @ViewBuilder
    private func photo(_ url: URL, label: String) -> some View {
        VStack(spacing: 4) {
            AsyncImage(url: url) { phase in
                switch phase {
                case .success(let image):
                    image.resizable().scaledToFit()
                        .frame(maxWidth: .infinity)
                case .failure:
                    RoundedRectangle(cornerRadius: 10).fill(TTTheme.cardInterior)
                        .frame(height: 150)
                        .overlay(Image(systemName: "photo.badge.exclamationmark"))
                default:
                    RoundedRectangle(cornerRadius: 10).fill(TTTheme.cardInterior)
                        .frame(height: 150)
                        .overlay(ProgressView().tint(TTTheme.teal))
                }
            }
            .frame(maxWidth: .infinity)
            .clipShape(RoundedRectangle(cornerRadius: 10))
            Text(label)
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(TTTheme.muted)
        }
    }

    var body: some View {
        Group {
            if aiURL != nil || archiveURL != nil {
                VStack(alignment: .center, spacing: 12) {
                    if let aiURL {
                        photo(aiURL, label: "Imagen IA")
                    }
                    if let archiveURL, archiveURL != aiURL {
                        // Keep the archive photo beneath the AI original.
                        photo(archiveURL, label: "Fotografía de archivo")
                    }
                }
                .frame(maxWidth: .infinity)
            } else {
                Label("Sin imagen IA ni foto de archivo", systemImage: "photo")
                    .font(.caption2).foregroundStyle(TTTheme.muted)
            }
        }
        .frame(maxWidth: .infinity)
    }
}
