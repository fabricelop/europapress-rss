"""Preflight: native iPhone editor and PlumeImpactor Live Activity (no Home widgets)."""
from pathlib import Path
import re

root = Path(__file__).resolve().parents[1]
project = (root / "project.yml").read_text(encoding="utf8")
store = (root / "TTActualidad/EditorialStore.swift").read_text(encoding="utf8")
activity = (root / "TTActualidadLive/TTActualidadLive.swift").read_text(encoding="utf8")
widget_source = (root / "Shared/RefreshLiveCountsIntent.swift").read_text(encoding="utf8")
shared = (root / "Shared/LiveCountsAttributes.swift").read_text(encoding="utf8")
app = (root / "TTActualidad/TTActualidadApp.swift").read_text(encoding="utf8")
dashboard = (root / "TTActualidad/TTDashboard.swift").read_text(encoding="utf8")
actions = (root / "TTActualidad/EditorialActionPanels.swift").read_text(encoding="utf8")
auth = (root / "TTActualidad/GitHubEditor.swift").read_text(encoding="utf8")

assert "NSSupportsLiveActivities: true" in project
assert "ASSETCATALOG_COMPILER_APPICON_NAME: AppIcon" in project
assert (root / "art/AppIcon.svg").is_file()
assert "V2NativeDashboard()" in app
native_dashboard = (root / "TTActualidad/V2NativeDashboard.swift").read_text(encoding="utf8")
assert "TTDashboard()" in native_dashboard
assert "V2TrendsFallbackView(feed: feed, nativeV2: true)" in native_dashboard
assert 'Button("BOL")' in native_dashboard
assert 'original.publicationCount).map(String.init)' in native_dashboard
assert "0x090b0f" in native_dashboard
assert "0x10141b" in native_dashboard
assert "0x121720" in native_dashboard
assert "0x6b1e27" in (root / "TTActualidad/V2TrendsFallback.swift").read_text(encoding="utf8")
assert "No se ha podido cargar la lista privada" in native_dashboard
assert "NewsSubmissionSheet" in dashboard and "EditorialActions" in dashboard
assert "ttactualidad_manual_news_v1" in auth and "ttactualidad_action_v1" in auth
assert "kSecClassGenericPassword" in auth and "https://api.github.com/" in auth
assert "TTActualidadLive:" in project
assert "type: app-extension" in project
assert "WidgetBundle" in activity and "ActivityConfiguration(for: LiveCountsAttributes.self)" in activity
assert "StaticConfiguration" not in activity and "AppIntentConfiguration" not in activity
assert "newsReady" in shared and "trendsReady" in shared
assert "ttactualidad://noticias" in activity and "ttactualidad://tendencias" in activity
assert "Activity<LiveCountsAttributes>.request" in store
assert "Activity<LiveCountsAttributes>.activities" in store
assert "staleDate:" in store and "context.isStale" in activity
assert "ttittulares/prepared.json" in store
assert "ttittulares/decisions.json" in store
for name in ("trends/telegram-manual-explained.json", "trends/requests.json",
             "trends/telegram-image-deliveries.json", "trends/mobile-decisions.json",
             "trends/editorial-queue.json", "trends/recent.json"):
    assert name in store, name
for source in (project, store, activity, shared, app):
    assert not re.search(r"workers\.dev|pages\.dev|cloudflare\.com|vercel\.app", source, re.IGNORECASE), "Cloudflare/Vercel dependency"
assert "BGTaskScheduler" not in store
assert "https://raw.githubusercontent.com/fabricelop/europapress-rss/main/" in store
assert "partialData: partial" in store
assert "recentHeadline" in shared and "latestHeadline" in widget_source
print("TT_ACTUALIDAD_IOS_PREFLIGHT_OK")

# Gallery is explicitly archive-only: no AI retrieval or generated-image fallback.
catalog = (root / "TTActualidad/ArchivePhotoCatalog.swift").read_text(encoding="utf8")
gallery = (root / "TTActualidad/ArchivePhotoGallery.swift").read_text(encoding="utf8")
assert 'trends/archive-images/' in catalog and 'ttittulares/archive-images/' in catalog
assert 'generated-images' in catalog and '!image.path.lowercased().contains("generated-images")' in catalog
assert 'ArchivePhotoCatalog.resolved(' in store
# A dedicated photo-gallery filter was intentionally removed from the UI.
# Archive-photo support inside each expanded editorial card remains available.
assert 'chip("Fotos archivo"' not in dashboard
assert 'ArchivePhotoGallery' not in dashboard
assert 'quickButton("Copiar F Archivo", "photo")' in actions
assert 'lineLimit(expanded ? nil : 2)' in dashboard
assert 'movementLabel' in dashboard and 'rankColor' in dashboard
assert 'Copiar foto de archivo' in gallery
assert 'quickLink("Proyecto TT"' in actions
assert 'quickLink("TTImages"' not in actions

# Urgent/manual editor must open the already signed-in ChatGPT iOS app,
# never the unauthenticated browser homepage. Trend links open the fixed project.
assert 'quickButton("URGENTE · Elaborar ya"' in actions
assert actions.count('quickButton("Abrir ChatGPT"') == 1
assert 'URL(string: "chatgpt://")' in actions
assert 'URL(string: "com.openai.chat://")' in actions
assert 'UIApplication.shared.open(primary, options: [:])' in actions
assert 'openChatGPTApp()' in actions
assert 'URL(string: "https://chatgpt.com/")' not in actions
assert 'https://chatgpt.com/g/g-p-6aad81af6424819194017c5a04d611db/project' in (root / 'TTActualidad/EditorialActionPolicy.swift').read_text()
assert 'EditorialActionPolicy.projectURL' in actions

# Editorial UX and durable GitHub session contract.
assert "SecureSession" in auth and 'save("session", value: saved)' in auth
assert "refreshTask" in auth and "renewOnForeground()" in dashboard
assert "LazyVGrid" in dashboard and "ScrollView(.horizontal" not in dashboard
assert "case sinRevisar" not in store
assert 'filterChip("Sin revisar"' not in dashboard
assert "operationHistory" in store and "pendingOperationsCount" in store
assert "newsWorking" in shared and "trendsWorking" in shared and "pendingActions" in shared
assert "RefreshLiveCountsIntent()" in activity
assert "partialData: partial" in store

# Top 30: six trend filters in two rows of three; Nuevas removed.
assert "case movimientos" not in store
assert 'filterChip("↑↓ Cambios"' not in dashboard
assert "count: 3), spacing: 5)" in dashboard
assert dashboard.count('filterChip("') == 11  # 6 trends and 5 news
assert "softCardColor" in dashboard and "colors: [softCardColor, TTTheme.cardInterior]" in dashboard
assert "rankColor, in: RoundedRectangle" in dashboard

# Direct navigation, real radar entrants and durable unread state.
assert 'Abrir noticias en Listas' in dashboard
assert 'Abrir tendencias en Listas' in dashboard
assert 'store.radarNewNames.contains(item.name)' in dashboard
assert 'updateRadarEntrants(' in store and 'RankMovement.newNames' in store
assert 'TTActualidad.radar.lastVersion.v1' not in store
assert 'TTActualidad.unread.news.v1' in store and 'TTActualidad.unread.trends.v1' in store
assert 'quickButton("Preparar novedad"' not in actions
assert 'quickButton("Reelaborar"' not in actions
assert 'quickButton("Elaborar desde 0"' in actions

# Fresh news rewrite keeps 0.4.3 semantics consistent across iOS and backend.
assert 'quickButton("Elaborar desde 0"' in actions
assert 'action.decision == "rework"' in store
assert 'item["rewrite_pending"] as? Bool != true' in store
assert (root.parents[1] / "pilot/rework_ttittulares.py").exists()

# Pending operations stay visible after restarting; no optimistic success.
pending_panel = (root / "TTActualidad" / "PendingOperationsPanel.swift").read_text()
assert "PendingOperationsPanel().environmentObject(store)" in dashboard
assert "TTActualidad.operations.v1" in store and "requestID: String? = nil" in store
assert "reconcileOperationHistory(" in store
assert 'pilot/ttactualidad-action-receipts.json' in store
assert '"Sin confirmar"' in store and '"Esperando GitHub"' in store
assert "Conciliar órdenes con GitHub" in pending_panel
assert "Órdenes por confirmar" in pending_panel
assert "requestID: requestID" in actions and "requestID: requestID" in auth

# A terminal GitHub deletion must remove BOTH canonical and optimistic work.
assert 'closedTrends(manual: manual, requests: requests' in store
assert 'retireClosedTrendOverlays(' in store
assert 'if closedAfterRequest || newsTerminal {' in store
assert 'stage = "Retirada"' in store
assert '"deleted_at", "dismissed_at", "updated_at"' in store
assert 'finishedByName[norm(name)]' in store
assert 'private func operationIdentity(_ operation: EditorialOperation)' in store
assert '["ttittulares", "ttendencias"].contains(project)' in store
assert 'case "Confirmada", "En Listas", "Verificada", "Retirada"' in pending_panel

# Legacy unconfirmed operations from pre-0.4.4 lack request IDs.
# They must reconcile using stable project, event ID, revision, action and time.
assert 'private func operationIdentity(_ operation: EditorialOperation)' in store
assert 'let receipt = remote' in store
assert 'Self.str(row, "event_id") == id' in store
assert 'Self.str(row, "decision") == operation.kind' in store
assert 'Self.int(row, "revision") == identity.revision' in store
assert 'operation.createdAt.addingTimeInterval(-180)' in store
assert '"ttittulares/decisions.json"' in store
assert 'freshReceipts || freshNewsDecisions || freshTrendClosures' in store
assert 'stage = "Confirmada"' in store

# A successful Github deletion must be durable across stale/cached snapshots.
assert "struct EditorialTombstone: Codable" in store
assert '"TTActualidad.confirmed-terminals.v1"' in store
assert "accumulateConfirmedTerminals(docs, downloaded)" in store
assert "canonicalSnapshot = applyConfirmedTerminals(built.snapshot)" in store
assert "snapshot = applyConfirmedTerminals(updated)" in store
assert '"pilot/ttactualidad-action-receipts.json"' in store
assert '"ttittulares/decisions.json"' in store
assert '"trends/mobile-decisions.json"' in store
assert "revision <= tombstone.revision" in store
assert "persistTerminals()" in store
assert "case .verified:" in store and "markTerminal(project: project" in store
assert "news: canonicalSnapshot.news," in store

# Every Tremending story retains its real Público URL and exposes an external link.
assert 'sourceURL: URL(string: Self.str(item, "url"))' in store
assert 'news.status == "TREMENDING"' in actions
assert 'quickButton("Ver en Público", "arrow.up.right.square")' in actions
assert 'openURL(original)' in actions
assert 'url.path.hasPrefix("/tremending/")' in actions
assert 'url.scheme?.lowercased() == "https"' in actions

# Publish/non-publish is a deliberate two-button confirmation on ready Lists.
assert 'Button("Publicado · Quitar de Listas")' in actions
assert '"No publicado · Quitar de Listas"' in actions
# Grouped originals must use precisely the same actions as ordinary trends.
assert 'if let trend, trend.isCovered {' not in actions
assert 'quickButton(isPendingTrend ? "Quitar" : "Quitar de Listas"' in actions
assert 'request(isPendingTrend ? "retire" : "deleted")' in actions
assert 'quickButton("Elaborar desde 0"' in actions
assert 'quickButton("Añadir imagen", "photo.on.rectangle.angled")' in actions
assert 'quickLink("Proyecto TT", "folder"' in actions
assert 'quickButton("Volver a evaluar"' not in actions
# 0.4.45: one explicit non-publication batch for every trend in Listas.
assert 'Label("Retirar todas las tendencias (' in dashboard
assert 'private var allTrends: [TrendItem]' in dashboard
assert 'store.snapshot.trendListas.filter {' in dashboard
assert 'buffer.hidesFromListas(project: "ttendencias"' in dashboard
assert 'confirmRemoveAllTrends' in dashboard
assert 'Button("Retirar \\(removeAllSelection.count) · No publicadas"' in dashboard
assert 'github.removeAllTrendsFromListas(' in dashboard
assert 'decision": "remove_all_trends"' in auth
assert '"ttactualidad_group_listas_v1"' in auth
assert 'requestID: String) async -> WriteResult' in auth
assert 'request("rework")' in actions
assert 'trend?.isCovered == true && intent == "rework"' not in actions
assert 'La orden se confirmará con GitHub.' in actions
assert 'let preserveCoveredOriginal = action.decision == "rework"' in store
assert 'if preserveCoveredOriginal { return original }' in store
assert '!preserveCoveredOriginal' in store

assert 'trend?.isCovered != true' not in actions
assert 'submit("published")' in actions and 'submit("deleted")' in actions
assert '"pilot/ttactualidad-publication-events.json"' in store
assert "func publicationsLast24h(project: String, now: Date = Date()) -> Int?" in store
assert "now.addingTimeInterval(-86_400)" in store
assert "$0.confirmedAt > lowerBound && $0.confirmedAt <= now" in store
assert 'publicationLedgerAvailable = false' in store
assert 'Self.str(row, "decision") == "published"' in store
assert 'TimelineView(.periodic(from: .now, by: 60))' in dashboard
assert 'published24hChip("TTiT", project: "ttittulares"' in dashboard
assert 'published24hChip("TTen", project: "ttendencias"' in dashboard
assert '"published" : "deleted"' not in store or 'action.decision == "published"' in store

# Publication badge must observe every verified receipt and never stall full UI.
assert '@Published private var publicationEvents: [PublicationEvent]' in store
assert 'func refreshPublicationCounters(' in store
assert 'expectedProject: project, expectedID: id' in store
assert 'async let ledger = fetchPublicationJSON(' in store
assert 'async let receipts = fetchPublicationJSON(' in store
assert 'publicationEvents = Array(unique.values)' in store
assert 'guard !isLoading else { return }' in store
assert 'lastCompletedRefresh' in store
assert 'refreshIfStale(minInterval: TimeInterval = 120)' in store
assert 'refreshRequested' not in store
assert 'isManuallyRefreshing' in dashboard
assert '.refreshable {' not in dashboard
assert '.onChange(of: scenePhase)' not in dashboard
assert 'refreshIfStale(minInterval: 120)' in app
assert 'refresh(manual: true)' in dashboard

# 0.4.11: Chronological 24h audit, no redundant editorial hub or swipe-refresh copy.
history = (root / "TTActualidad/PublishedHistorySheet.swift").read_text()
assert "struct ConfirmedPublication: Identifiable" in store
assert "func publicationsHistoryLast24h(" in store
assert "if $0.confirmedAt != $1.confirmedAt" in store
assert 'publicationSheet = PublicationSheetRoute(project: project)' in dashboard
assert '.sheet(item: $publicationSheet)' in dashboard
assert 'PublishedHistorySheet(project: selection.project)' in dashboard
assert 'history.count - index' in history and 'history.enumerated()' in history
assert 'item.confirmedAt, format: .dateTime.day()' in history
assert 'showEditorialHub' not in dashboard
assert 'GitHub directo · Sin Cloudflare' not in dashboard
assert 'Última actualización' in dashboard
assert 'Desliza para actualizar' not in dashboard
assert 'Pulsa el botón de actualizar arriba' in dashboard

# 0.4.12 editor hints: request provenance + old investigations remain visible.
hints_sheet = (root / "TTActualidad" / "TrendHintsSheet.swift").read_text()
assert 'TextEditor(text: $hints)' in hints_sheet
assert 'submitTrendHints(' in hints_sheet and 'requestID: requestID' in hints_sheet
assert 'decision: "hints"' in hints_sheet
assert 'quickButton("Aportar Pistas"' in actions
assert 'case "hints": return "Aportar pistas e investigar"' in store
assert 'var unexplainedTrends: [TrendItem]' in store
assert 'buildUnexplainedTrends(' in store
assert 'SIN EXPLICACIÓN' in store and 'SIN EXPLICACIÓN' in dashboard
assert 'store.snapshot.unexplainedTrends' in dashboard
assert 'case "SIN EXPLICACIÓN": return "PISTAS"' in dashboard
assert 'decision == "hints"' in store
assert '"hints": text' in auth
assert 'await store.refreshIfStale(minInterval: needsFastProgress ? 45 : 180)' in dashboard
assert 'MARKETING_VERSION: "0.4.92"' in project
assert 'CURRENT_PROJECT_VERSION: "117"' in project
print("TT_ACTUALIDAD_IOS_HINTS_PREFLIGHT_OK")

# 0.4.45: remove image deletion UI/API and trend→news UI. Keep news functionality.
assert 'quickButton("Enviar a TTiTTulares"' not in actions
assert 'sendTrendToNews(_ trend: TrendItem)' not in actions
assert 'originTrend: trend' not in actions
assert 'quickButton("Eliminar imagen IA"' not in actions
assert 'confirmSiteAICatalogRemoval' not in actions
assert 'removeSiteAIImageFromCatalog(' not in auth
assert 'siteImageSHA256' in store
assert 'resolvedSHA256(' in (root / "TTActualidad/SiteAIImageCatalog.swift").read_text()
assert 'beginManualNews(requestID: requestID, title: headline,' not in actions
assert 'fromTrend: true' not in actions
assert 'originTrend: TrendItem? = nil' in auth
assert 'payload["origin_trend"]' in auth
assert 'case "De tendencia a noticia": return "Tendencia → TTiTTulares"' in store
assert 'operation.kind == "De tendencia a noticia"' not in store or 'De tendencia a noticia' in store
assert '["Nueva noticia", "De tendencia a noticia"].contains(operation.kind)' in store
print("TT_ACTUALIDAD_IOS_TREND_TO_NEWS_PREFLIGHT_OK")

# 0.4.17: stale GitHub-inactive orders recover and the verified publish counter
# increments without blocking the rest of the interface.
assert "retireAbandonedTrendOperations(" in store
assert "await store.refreshIfStale(minInterval: 0)" in hints_sheet
assert 'guard !receiptExists else { continue }' in store
assert 'guard !isWorking else { continue }' in store
assert 'publicationEvents.append(PublicationEvent(' in store
assert 'func requestEditorialRun(project: String)' in auth
assert '"control/ttendencias-run-trigger"' in auth
assert 'headName.hasPrefix("control/ttittulares-run-trigger")' in auth
assert 'requestEditorialRun(project: project)' in dashboard
assert 'Solicitar procesamiento de' in dashboard
assert 'CURRENT_PROJECT_VERSION: "117"' in project
print("TT_ACTUALIDAD_IOS_0414_EDITORIAL_RUN_PREFLIGHT_OK")

# 0.4.17: cancel PROCESSING without adding to Listas, and separate
# unacknowledged GitHub commands from already registered editorial work.
assert 'quickButton("Suprimir · No pasar a Listas"' in actions
assert '"¿Suprimir esta noticia en elaboración?"' in actions
assert 'intent == "discard" && news?.status == "EN ELABORACIÓN"' in actions
assert '["Enviando", "Esperando GitHub", "Pendiente de GitHub",\n         "Sin confirmar"].contains(status)' in store
assert 'operationHistory.filter(\\.isOutstanding).count' in store
assert 'Text("Órdenes por confirmar")' in pending_panel
assert 'terminalMarks["ttittulares:" + draft.id] != nil' in store
assert 'CURRENT_PROJECT_VERSION: "117"' in project
print("TT_ACTUALIDAD_IOS_0415_SUPPRESS_PREFLIGHT_OK")

# 0.4.17: no Home Screen widgets; the same .appex serves a real Live Activity.
assert not (root / "TTActualidadLive/TTActualidadHomeWidgets.swift").exists()
assert "TTActualidadHomeWidget()" not in activity
assert "StaticConfiguration" not in activity and "AppIntentConfiguration" not in activity
assert "WidgetCenter.shared" not in store
assert 'recentHeadline' in shared and 'recentHeadline: source.latestHeadline' in widget_source
assert "ÚLTIMA NOTICIA LISTA" in activity
assert "PUBLICADAS · ÚLTIMAS 24 H" in activity
assert "newsPublished24h" in activity and "trendsPublished24h" in activity
assert 'publishedCountsAvailable' in shared
assert 'pilot/ttactualidad-publication-events.json' in widget_source
assert "retireAbandonedNewsOperations(" in store
assert 'requestID: requestID' in actions and 'requestID: requestID' in hints_sheet
assert 'MARKETING_VERSION: "0.4.92"' in project
assert 'CURRENT_PROJECT_VERSION: "117"' in project
print("TT_ACTUALIDAD_IOS_0417_LIVE_NO_WIDGETS_PREFLIGHT_OK")


# 0.4.20: navigation must not block on large GitHub JSON or archive trees.
assert 'EditorialDocumentLoader.load(paths: paths)' in store
assert 'private enum EditorialDocumentLoader' in store
assert 'private struct EditorialDocumentLoad: @unchecked Sendable' in store
assert 'private nonisolated(unsafe) static let parsedISODates: NSCache<NSString, NSDate>' in store
assert 'cache.countLimit = 8192' in store
assert 'terminalMarksNeedSave' in store
catalog = (root / "TTActualidad/ArchivePhotoCatalog.swift").read_text(encoding="utf8")
assert 'private actor ArchivePhotoMemory' in catalog
assert 'if let fresh = await memory.fresh()' in catalog
assert 'Date().timeIntervalSince(modified) < 600' in catalog
assert 'TimelineView(.periodic(from: .now, by: 60))' in dashboard
assert 'TimelineView(.periodic(from: .now, by: 1))' not in dashboard
# Keep urgent/manual ChatGPT navigation and explicit project shortcut.
assert 'launchUrgentEditorial()' in actions
assert 'openChatGPTApp()' in actions
assert 'TTActualidad.chatGPTProjectLink.v1' not in actions
assert 'openEditorialChat()' not in actions
assert actions.count('quickLink("Proyecto TT"') == 1
print("TT_ACTUALIDAD_IOS_0420_PERFORMANCE_PREFLIGHT_OK")


# 0.4.21: the compact Dynamic Island itself exposes all six verified metrics.
# +working is not a GitHub write receipt; it counts editorial work in progress.
assert 'private func compactCounts(' in activity
assert 'prefix: "N", ready: context.state.newsReady' in activity
assert 'working: context.state.newsWorking' in activity
assert 'published24h: context.state.newsPublished24h' in activity
assert 'prefix: "T", ready: context.state.trendsReady' in activity
assert 'working: context.state.trendsWorking' in activity
assert 'published24h: context.state.trendsPublished24h' in activity
assert 'publishedAvailable: context.state.publishedCountsAvailable' in activity
assert 'Text("24h")' in activity
assert 'publishedAvailable ? String(published24h) : "—"' in activity
assert 'context.isStale || context.state.partialData' in activity
assert 'Text(context.state.checkedAt, format: .dateTime.hour().minute())' in activity
assert 'openChatGPTApp()' in actions and 'openEditorialChat()' not in actions
print("TT_ACTUALIDAD_IOS_0421_COMPACT_ISLAND_PREFLIGHT_OK")

# Copiar GAG real del iPhone: ilustración pura, no tarjeta de noticia.
assert 'GAG_VISUAL_NATIVE_V2' in actions
for token in ('SOLO IMAGEN', 'SIN NINGÚN TEXTO', 'franja inferior', 'SIN BANDA INFERIOR', 'Más gag, menos barroquismo', 'PROHIBIDO dibujar guindillas'):
    assert token in actions, token
assert 'quickButton("Añadir imagen", "photo.on.rectangle.angled")' in actions
print("TT_ACTUALIDAD_IOS_GAG_NATIVE_V2_OK")
# Two new actions are available for trends only. The preexisting GAG button
# must remain untouched; the Site route is an explicit copy and paste job.
assert 'quickButton("Copiar imagen Site", "square.on.square")' not in actions
assert 'quickButton("Abrir chat TT", "plus.bubble")' not in actions
assert 'quickLink("Proyecto TT", "folder"' in actions
assert 'copyTrendSiteImagePrompt()' in actions
assert 'openTTProject()' in actions
assert 'TTENDENCIAS_SITE_ATTACH_EXISTING_V1' in actions
assert 'attach_trend_image' in actions and 'verify_trend_image' in actions
assert 'inspect_top30_images' in actions
for token in ('siteImageEditorialID', 'siteImageRevision', 'siteImageExplainedAt'):
    assert token in store, token
assert 'UserDefaults.standard.set(url.absoluteString' in actions
assert 'url.path.hasPrefix("/g/g-p-")' in actions
assert 'let leader = displayed.isCovered' in actions
assert '$0.editorialID == displayed.coveredByID && !$0.isCovered' in actions
assert 'Esta ficha aún no tiene identidad editorial completa' in actions
assert 'PENDIENTE DE EXPLICACIÓN' in actions
assert 'site-term-' in actions and 'scope term' in actions
assert 'adjunta el PNG ORIGINAL' in actions or 'Adjunta el PNG ORIGINAL' in actions
assert 'LAUNCHED sin entrega NO prohíbe' in actions
assert 'NO uses ImageGen ni generes' in actions
assert 'utiliza ChatGPT Images AHORA' not in actions
assert 'Si no está adjunta o no puedes' in actions
assert 'no la sustituyas: omite attach' in actions
assert 'status verified, ruta pública real y SHA-256' in actions
assert 'Conserva tu PNG.' in actions
assert 'No se puede crear un prompt seguro.' not in actions
assert 'quickButton("Añadir imagen", "photo.on.rectangle.angled")' in actions
print("TT_ACTUALIDAD_IOS_SITE_IMAGE_CHAT_BUTTONS_OK")
# v0.4.33: one original PNG appears in Site and in the matching trend card.
# Archive-photo gallery stays archive-only; no new paid API or PC pipeline.
ai = (root / "TTActualidad/SiteAIImageCatalog.swift").read_text(encoding="utf8")
live = (root / "TTActualidad/TTDashboard.swift").read_text(encoding="utf8")
for text in ('trends/site-ai-images.json', 'site-ai-images.json', 'target_id',
             'explained_at', 'explanation', 'revision', 'sha256',
             'ttactualidad-tendencias.rainyraven22.chatgpt.site'):
    assert text in ai, text
assert 'record.explanation == explanation' in ai
assert 'record.explained_at == explainedAt' in ai
assert 'url.host?.lowercased() == siteHost' in ai
assert 'siteImageURL: SiteAIImageCatalog.resolved(' in store
assert 'siteImageURL: trend.siteImageURL' in store
assert 'TrendSiteOrArchiveImage(aiURL: item.siteImageURL' in live
assert 'photo(archiveURL, label: "Fotografía de archivo")' in live
assert 'trends/site-ai-images.json' in actions
assert 'APP: manifest verified/pending' in actions
assert 'TTENDENCIAS_SITE_ATTACH_EXISTING_V1' in actions
print("TT_ACTUALIDAD_IOS_0432_SITE_AI_IMAGES_PREFLIGHT_OK")
# Grouped and joint cards keep ordinary colors, actions, and AI/archived photos.
assert 'quickButton("Publicar en X", "square.and.arrow.up") { publishOnX() }' in actions
assert 'quickButton("Copiar F Archivo", "photo")' in actions
assert actions.count('quickButton("Copiar F Archivo", "photo")') == 1
assert 'news?.siteImageURL ?? trend?.siteImageURL' in actions
assert 'EditorialActionPolicy.imageURL(ai: ai' in actions
assert 'UIPasteboard.general.image = image' in actions
assert 'now.timeIntervalSince($0) <= 48 * 3600' in store
assert 'Text("Agrupada")' in dashboard
assert 'Text(item.status == "AGRUPADA" || item.status == "CONJUNTA" ? "EXPLICADA" : item.status)' in dashboard
assert 'groupedPurple' not in dashboard
assert 'highlightGroupedOriginals' not in dashboard
assert 'Imagen IA verificada' in dashboard
assert 'minorEditorialEdit(old:' in ai
assert 'recentEnough(old:' in ai
assert 'matchedEntry(id:' in ai
assert 'Date().timeIntervalSince(operation.createdAt) >= 60 * 60' in store
assert 'let rejectionReason = receipt.map' in store
assert 'case "Caducada"' in pending_panel
assert 'let explanation = fresh ? candidate : [:]' in store
print("TT_ACTUALIDAD_IOS_0433_PURPLE_PHOTO_FRESHNESS_PREFLIGHT_OK")





assert 'filterChip("Nuevas"' not in dashboard
assert 'case nuevas = "Nuevas"' not in store

# 0.4.47: real AI image parity for news, distinct from archive photographs.
news_ai = (root / "TTActualidad/NewsAIImageCatalog.swift").read_text(encoding="utf8")
assert (root.parents[1] / "ttittulares/site-ai-images.json").exists()
assert 'ttittulares/site-ai-images.json' in news_ai
assert 'ttittulares/generated-images/' in news_ai
assert 'ai["generated"] as? Bool == true' in news_ai
assert 'ai["provider"] as? String == "chat-imagegen"' in news_ai
assert 'if let current = catalog[key(id, revision)]' in news_ai
assert 'record.revision < revision' not in news_ai or '$0.revision < revision' in news_ai
assert 'NewsAIImageCatalog.load()' in store
assert 'NewsAIImageCatalog.assigned(' in store
assert 'NewsAIImageCatalog.preparedImage(' in store
assert 'siteImageURL: verifiedAI?.url' in store
assert 'siteImageSHA256: verifiedAI?.sha256' in store
assert 'siteImageURL: item.siteImageURL' in store
assert 'if let ai = item.siteImageURL' in dashboard
assert 'if let archive = item.imageURL' in dashboard
assert 'quickButton("Crear Foto IA", "photo.badge.plus")' in actions
assert 'TTITTULARES_GITHUB_ATTACH_EXISTING_V1' in actions
assert 'quickLink("Proyecto TT", "folder"' in actions
assert '"TEXTO EDITORIAL EXACTO (SOLO CONTEXTO, JAMÁS ROTULAR):' in actions
assert 'news?.verifiedFacts' in actions
assert 'news?.siteImageURL ?? trend?.siteImageURL' in actions
assert 'EditorialActionPolicy.imageURL(ai: ai' in actions
assert 'MARKETING_VERSION: "0.4.92"' in project
assert 'CURRENT_PROJECT_VERSION: "117"' in project
print("TT_ACTUALIDAD_IOS_046_NEWS_AI_PARITY_OK")

# 0.4.47: no regressions to Copiar GAG's v0.4.44 generate+attach+verify+sync contract.
assert 'TTENDENCIAS_MANUAL_IMAGE_AND_SITE_V7' in actions
assert 'TTENDENCIAS_MANUAL_IMAGE_AND_SITE_V7 — GAG + WEB + APP' in actions
assert 'TTITTULARES_MANUAL_IMAGE_AND_WEB_V1' in actions
assert "EditorialActionPolicy.prompt(visual: visualPrompt" in actions
assert 'automaticTrendImageBindingPrompt' in actions
assert 'automaticNewsImageBindingPrompt' in actions
assert 'inspect_top30_images' in actions and 'attach_trend_image' in actions
assert 'verify_trend_image' in actions
assert 'trends/site-ai-images.json' in actions
assert 'ttittulares/site-ai-images.json' in actions
assert 'ttittulares/generated-images/<event_id>-r<revision>-manual-<sha12>.png' in actions
assert 'SITE verified' in actions and 'APP verified' in actions
assert 'IMAGEN GENERADA; SITE Y APP PENDIENTES' in actions
assert 'IMAGEN GENERADA; WEB Y APP PENDIENTES' in actions
assert 'No generes una segunda imagen' in actions
assert 'GitHub' in actions
assert 'MARKETING_VERSION: "0.4.92"' in project
assert 'CURRENT_PROJECT_VERSION: "117"' in project
print("TT_ACTUALIDAD_IOS_047_GAG_ATTACH_SYNC_REGRESSION_OK")

# 0.4.47 build 53: one identical image-action panel for news and trends.
assert actions.count('quickButton("Añadir imagen", "photo.on.rectangle.angled")') == 1
assert actions.count('quickButton("Crear Foto IA", "photo.badge.plus")') == 1
assert actions.count('quickLink("Proyecto TT", "folder"') == 1
assert 'copyTrendSiteImagePrompt()' in actions and 'copyNewsImageAssociationPrompt()' in actions
assert 'news == nil ? automaticTrendImageBindingPrompt' in actions
assert 'automaticNewsImageBindingPrompt' in actions
print("TT_ACTUALIDAD_IOS_046_NEWS_TRENDS_SHARED_IMAGE_ACTIONS_OK")

# Build 54: archival photos must remain visible even after IA appears.
assert 'photo(aiURL, label: "Imagen IA")' in live
assert 'photo(archiveURL, label: "Fotografía de archivo")' in live
assert 'if let archive = item.imageURL' in live
assert 'if let current = catalog[key(id, revision)]' in news_ai
assert '$0.revision < revision' in news_ai
assert 'bestRevision = old' in catalog
assert 'CURRENT_PROJECT_VERSION: "117"' in project
print("TT_ACTUALIDAD_IOS_046_BUILD54_DUAL_IMAGES_STABLE_ID_OK")


# iPhone card regression: the two verified sources must stack vertically and
# must not crop at a fixed height. Preserve originals, labels and action IDs.
_news_start = dashboard.index("private struct NewsTile:")
_trend_start = dashboard.index("private struct TrendTile:")
_dual_start = dashboard.index("private struct TrendSiteOrArchiveImage:")
_news_ui = dashboard[_news_start:_trend_start]
_trend_ui = dashboard[_dual_start:]
assert 'VStack(alignment: .center, spacing: 12)' in _news_ui
assert 'VStack(alignment: .center, spacing: 12)' in _trend_ui
assert 'HStack(alignment: .top, spacing: 8)' not in _news_ui
assert 'HStack(alignment: .top, spacing: 8)' not in _trend_ui
assert 'image.resizable().scaledToFit()' in _news_ui
assert 'image.resizable().scaledToFit()' in _trend_ui
assert '.frame(height: 145)' not in _news_ui
assert '.frame(height: 145)' not in _trend_ui
for label in ('"Imagen IA"', '"Fotografía de archivo"'):
    assert label in _news_ui and label in _trend_ui, label
assert 'archive != item.siteImageURL' in _news_ui
assert 'archiveURL != aiURL' in _trend_ui
assert 'EditorialActions(news: item, github: github, showSettings: $settings)' in _news_ui
print("TT_ACTUALIDAD_STACKED_DUAL_IMAGES_OK")


# 0.4.47 build57: native-only changes from the installed build55.
# No reliance on web/Cloudflare deploy or the obsolete iOS code in main.
assert project.count('CURRENT_PROJECT_VERSION: "117"') == 2
assert project.count('CFBundleVersion: "117"') == 2
assert 'TTActualidadXPost.payload(' in actions
x_post = (root / 'TTActualidad' / 'TTActualidadXPost.swift').read_text()
assert 'private static let contentBudget = 280' in x_post
assert 'return text + sectionSeparator + site' in x_post
assert 'private static let sectionURLBudget = 23' in x_post
assert x_post.count('= "https://ttactualidad.rainyraven22.chatgpt.site/"') == 2
assert '"https://ttactualidad.rainyraven22.chatgpt.site/tendencias"' in x_post
assert '"https://ttactualidad.rainyraven22.chatgpt.site/noticias"' in x_post
assert 'legacyFooterURLs + [site, String(site.dropLast()), newsURL, String(newsURL.dropLast())]' in x_post
assert 'Same verified-AI indicator already used on trend cards.' in dashboard
assert 'Image(systemName: "sparkles")' in dashboard[_news_start:_trend_start]
assert 'Image(systemName: "photo")' in dashboard[_news_start:_trend_start]
assert 'TTActualidad/TTActualidadXPost.swift' in project
assert 'value: xText' in actions
assert 'JPEG' in actions and 'image/jpeg' in actions
assert 'PEGADA o ADJUNTADA' in actions
assert '<sha12>.<ext>' in actions
assert 'TTENDENCIAS_SITE_ATTACH_EXISTING_V1' in actions
assert 'mcp__TTendencias___TTActualidad__attach_trend_image' in actions
assert 'let leftDate = left.publishedAt ?? .distantPast' in store
assert 'if leftDate != rightDate { return leftDate > rightDate }' in store
assert 'when(item, ["prepared_at", "selected_at"])' in store
assert 'if left.revision != right.revision' in store
assert 'TTActualidad.chatgpt.projectTT.url' in actions
assert 'quickButton("Crear Foto IA", "photo.badge.plus")' in actions
assert 'quickButton("Añadir imagen", "photo.on.rectangle.angled")' in actions
assert 'quickButton("Publicar en X", "square.and.arrow.up")' in actions
# Preserve original stacked dual-image UI, verified images and Live Activity.
assert 'private nonisolated static func buildNews' in store
assert 'NewsAIImageCatalog.assigned(' in store
assert 'LiveCountsAttributes' in shared
print("NATIVE_BUILD56_LINKS_NEWS_ORDER_JPEG_NO_REGRESSION_OK")

# Build57: same primary actions, exact-source copies, separate prompts and X text parity.
for label in ("GPT Images", "Proyecto TT", "Copiar F Archivo", "Copiar Foto IA",
              "Publicar en X", "Copiar Texto", "Quitar de Listas", "Elaborar desde 0",
              "Aportar Pistas", "Crear Foto IA", "Añadir imagen"):
    if label == "Quitar de Listas":
        assert actions.count('quickButton(isPendingTrend ? "Quitar" : "Quitar de Listas"') == 1
    else:
        assert actions.count('quickButton("'+label+'"') + actions.count('quickLink("'+label+'"') == 1, label
assert 'copy(xText)' in actions and 'value: xText' in actions
assert 'await copyPhoto(ai: false)' in actions and 'await copyPhoto(ai: true)' in actions
assert 'imagePrompt(associate: false)' in actions and 'imagePrompt(associate: true)' in actions
assert 'news: news, github: github' in actions
assert 'project: project, eventID: id' in hints_sheet
assert '"project": project' in auth
print("NATIVE_BUILD57_UNIFIED_ACTIONS_OK")

# Build62: Important is APP-only, persisted after an exact server receipt.
importance = (root / 'TTActualidad/TrendImportance.swift').read_text()
assert 'Text(important ? "Quitar Importante" : "Importante")' in dashboard
assert 'showRank && store.snapshot.top30.contains' in dashboard
assert 'await github.setTrendImportance' in dashboard
assert 'store.confirmTrendImportance' in dashboard
assert 'if important { return .red }' in dashboard
assert 'TrendImportance.confirms(data, name: name, important: important)' in auth
assert 'importanceStartedAt == importanceGeneration' in store
assert 'api/trend-importance' in importance
assert 'TrendImportance.swift' in project
print("NATIVE_BUILD62_IMPORTANT_PERSISTENCE_OK")

assert 'RankMovement.newNames(Self.rows(recent, "items"))' in store
assert '["entered_top30_at", "entered_top10_at", "entered_at"]' in store
print("NATIVE_BUILD63_RANK_HISTORY_OK")

# Build64: private relation decisions do not replace independent editorial cards.
relations = (root / 'TTActualidad/EditorialRelationsView.swift').read_text()
relation_models = (root / 'TTActualidad/EditorialRelations.swift').read_text()
assert 'ListasGroupingControls' not in dashboard
assert 'Label("Agrupar"' not in dashboard
assert 'Eliminar agrupadas' not in dashboard
assert 'removeAllTrendsFromListas' in dashboard
assert 'Relaciones por revisar' not in dashboard
assert '"point.3.connected.trianglepath.dotted"' in actions
assert 'relationCounts.counts(trendID: editorialID' in actions
assert 'EditorialRelationCountsStore.shared' in actions
assert 'privateEditorialRelationsRequest' in auth
assert '/api/editorial-relations' in auth
assert 'expectedNews: news.identity' in relations
assert 'expectedTrend: trend.identity' in relations
assert 'commands[key] ?? UUID()' in relations
assert 'guard status == 200' in relations
assert 'EditorialRelationsPolicy.confirms' in relations
assert 'episodeFingerprint' in relation_models
print("NATIVE_BUILD64_RELATIONS_OK")

# Build65: the title stays on one line; exact receipts reconcile even when
# unrelated GitHub documents fail, and manual linking is secondary.
receipt_policy = (root / 'TTActualidad/EditorialReceiptPolicy.swift').read_text()
assert '.lineLimit(1)' in dashboard[dashboard.index('Text("TTActualidad")'):dashboard.index('Text("CONTROL EDITORIAL")')]
assert '.minimumScaleFactor(0.72)' in dashboard
assert 'reconcileDefinitiveReceipts(exactReceipts)' in store
assert 'reconcileDefinitiveReceipts(_ document:' in store
assert 'EditorialReceiptPolicy.resolution(' in store
assert 'receipt["request_id"] as? String == requestID' in receipt_policy
assert 'receipt["episodeFingerprint"]' not in receipt_policy  # Receipt identity is event + revision.
assert 'private var showManualLinking = false' in relations
assert 'DisclosureGroup("Elegir otra noticia"' in relations
assert '@State private var filter = "suggested"' in relations
assert 'ForEach(newsGroups, id: \\.stableIdentity)' in relations
assert 'Label("Guardar: ' in relations
assert 'DisclosureGroup(isExpanded: expansion(news))' in relations
assert 'Array(top30Names.prefix(30).enumerated())' in relations
assert 'model.saveSelection(' in relations
assert 'unlinks: changes.unlinks' in relations
assert 'action: "dismiss"' in relations
assert 'Solo se guardan los cambios que hagas' in relations
assert 'private var lookbackHours = 12' not in relations
assert 'Section("Ventana de noticias")' not in relations
assert 'Tendencias del Top 30' in relations
assert 'trendCard(rank: index + 1' in relations
assert 'Ocultar esta noticia' in relations and 'Restaurar' in relations
assert 'recentNews(' in relation_models and 'actionForSwitch(' in relation_models
assert 'top30Trends: store.snapshot.top30' not in dashboard
assert 'top30Trends: store.snapshot.top30' in actions
assert 'id: row.editorialID' in relations
assert 'revision: row.revision' in relations
assert 'matchingTop30Endpoint(' in relations
assert 'static func matchingTop30Endpoint(' in relation_models
assert '$0.text == renderedText' in relation_models
assert 'return matches.count == 1 ? matches[0] : nil' in relation_models
assert 'editorialRelationRecentNews()' in relations
assert 'historicalNews: [EditorialRelationEndpoint]' in relations
assert 'canonical.map(\\.news) + model.historicalNews' in relations
assert 'let candidates = (model.snapshot?.news ?? []) +' in relations
assert 'private func rebuildRelationIndex()' in relations
assert 'news.episodeFingerprint.isEmpty' in relations
# Exact IDs/revisions remain verified server-side; a missing optional fingerprint
# must never exclude a news candidate the editor can see and select.
assert '!news.episodeFingerprint.isEmpty else { return ([], []) }' not in relations
assert 'let endpoints = Array(indexedTrendEndpoints.values) +' in relations
assert 'EditorialRelationsPolicy.pairKey(news, trend)' in relations
assert 'static func pairKey(_ news:' in relation_models
assert 'static func persisted(_ items: [EditorialRelation]' in relation_models
assert 'EditorialRelationsPolicy.persisted(' in relations
assert 'snapshot?.items ?? []' in relations
assert 'No se dará por guardada hasta confirmarla en la web.' in relations
assert 'de los últimos 7 días que la mencionan' not in relations
assert '!candidate.episodeFingerprint.isEmpty' not in relation_models
assert 'func editorialRelationRecentNews() async throws' in auth
assert 'telegram/editorial-processing.json' in auth
assert 'pilot/ttactualidad-publication-events.json' in auth
assert 'ttittulares/status.json' in auth


assert 'suggestionsToDismiss(for: news)' not in relations
assert 'EditorialRelationsPolicy.canonical(' in relations
assert 'static func canonical(_ items: [EditorialRelation])' in relation_models
assert 'UserDefaults.standard.set(commands, forKey: commandStorageKey)' in relations
assert 'selectedTrend = endpoint' not in relations
assert 'EditorialReceiptPolicy.swift' in project
print("NATIVE_BUILD65_COMPACT_HEADER_AND_EXACT_RECEIPT_REGRESSION_OK")
# Build66: light, non-mutating GitHub order reconciliation is independent
# of image/radar payloads and must never dispatch an editorial command.
panel = (root / 'TTActualidad/PendingOperationsPanel.swift').read_text()
assert 'func reconcilePendingOperations() async' in store
assert 'EditorialDocumentLoader.load(paths: needed)' in store
assert 'reconcileDefinitiveReceipts(receipts)' in store
assert 'retireAbandonedNewsOperations(ready: ready, queue: queue' in store
assert 'retireAbandonedTrendOperations(requests:' in store
assert 'fresh[receiptPath] != nil' in store
assert 'fresh[newsDecisions] != nil' in store
assert 'let trendsQueue = "trends/editorial-queue.json"' in store
assert 'reconcileTerminalDecisions(decisions, project: "ttittulares")' in store
assert 'reconcileTerminalDecisions(decisions, project: "ttendencias")' in store
assert 'let trendsDecisions = "trends/mobile-decisions.json"' in store
assert 'operation.createdAt.addingTimeInterval(-180)' in store
assert 'Esta ficha ya tiene cierre posterior confirmado en GitHub' in store
assert '["deleted", "dismissed", "published"]' in store
focused = store[store.index('func reconcilePendingOperations() async'):store.index('func refresh(manual: Bool = false)')]
assert 'dispatch(' not in focused and 'submit(' not in focused
assert 'await store.reconcilePendingOperations()' in panel
assert 'Conciliar órdenes con GitHub' in panel
assert project.count('CURRENT_PROJECT_VERSION: "117"') == 2
assert project.count('CFBundleVersion: "117"') == 2
print("NATIVE_BUILD66_PENDING_GITHUB_RECEIPT_RECONCILIATION_OK")

# Build67: no stale "waiting GitHub" indicators after the remote rolling
# receipt window expires. Never mark unknown commands successful.
pending_policy = (root / 'TTActualidad/EditorialPendingPolicy.swift').read_text()
pending_panel = (root / 'TTActualidad/PendingOperationsPanel.swift').read_text()
focused = store[store.index('func reconcilePendingOperations() async'):
                store.index('func refresh(manual: Bool = false)')]
assert 'let needed = [receiptPath, newsReady, newsQueue, newsDecisions,' in focused
assert 'trendsQueue, trendsDecisions]' in focused
assert 'trendsRequests' not in focused  # Huge requests ledger is not required.
assert 'archiveUnverifiablePendingOperations(docs: docs, fresh: fresh)' in focused
assert 'reconciliationSummary = counts +' in focused
assert 'func archiveUnverifiablePendingOperations(' in store
assert 'age >= EditorialPendingPolicy.unidentifiedAge' in store
assert 'EditorialPendingPolicy.canArchive(' in store
assert 'hasReceipt: hasReceipt' in store
assert 'activeInQueue: active' in store
assert 'status: "Caducada"' in store and 'status: "No verificable"' in store
assert 'dispatch(' not in focused and 'submit(' not in focused
assert 'static let archivalAge: TimeInterval = 6 * 60 * 60' in pending_policy
assert 'receiptsFresh && queueFresh && decisionsFresh' in pending_policy
assert 'private var showEveryPending = false' in pending_panel
assert 'visiblePending' in pending_panel
assert 'store.reconciliationSummary' in pending_panel
assert 'EditorialPendingPolicy.swift' in project
assert 'CURRENT_PROJECT_VERSION: "117"' in project
assert 'CFBundleVersion: "117"' in project
assert 'pendingOperationsDiagnostic' in store
assert 'request_id=' in store
assert 'sin-identificador' in store
assert 'UIPasteboard.general.string = store.pendingOperationsDiagnostic' in pending_panel
assert 'Copiar diagnóstico' in pending_panel
print("NATIVE_BUILD67_STALE_ORDERS_AUDITED_NO_DISPATCH_OK")

# Build70: the old Copy+ChatGPT association button is retired in favor of
# editor-authenticated image upload with explicit web+app publication receipts.
manual_sheet = (root / 'TTActualidad/ManualEditorialImageSheet.swift').read_text(encoding='utf8')
assert 'quickButton("Crear y Asociar IA"' not in actions
assert 'quickButton("Añadir imagen"' in actions
assert 'ManualEditorialImageSheet(github: github' in actions
assert 'PhotosPicker(selection:' in manual_sheet
assert 'UIPasteboard.general.image' in manual_sheet
assert '.fileImporter(' in manual_sheet
assert 'Label("Subir y aprobar"' in manual_sheet
assert 'await github.uploadEditorialImage(' in manual_sheet
assert 'privateImageInboxRequest(' in manual_sheet
assert 'publication.appVerified == true && publication.sitesVerified == true' in manual_sheet
assert '"v1/images/manual"' in auth or '"/v1/images/manual"' in auth
assert '["pending", "existing", "approved_awaiting_publication"].contains(receipt.state)' in manual_sheet
print("NATIVE_BUILD69_MANUAL_IMAGE_UPLOAD_PREFLIGHT_OK")

# Historical image association: Listas is a workflow queue, not a lifetime
# image embargo. Both manual selection and explicit approval-failure recovery
# must validate original bytes against a stable ID and revision.
manual_button = actions[actions.index('quickButton("Añadir imagen"'):
                       actions.index('// Keep recovery/search available')]
assert 'trend?.inListas' not in manual_button
assert 'news?.status == "LISTA"' not in manual_button
github_association = auth[auth.index('func associateManualImageInGitHub'):
                          auth.index('// HTTP 204 is only a transport')]
assert 'trends/telegram-manual-explained.json' in github_association
assert 'site-ai-images.json' in github_association
assert 'generated-images/' in github_association
assert '48 * 3600' not in github_association
assert 'trends/mobile-decisions.json' not in github_association
assert 'originalURL.absoluteString' in github_association
assert 'No consta ninguna ficha histórica' in github_association
assert 'associateThroughGitHub(png)' in manual_sheet
assert '[404, 409, 503].contains(code)' in manual_sheet
assert '[404, 409, 503].contains(resultCode)' in manual_sheet
inbox = (root / 'TTActualidad/ImageApprovalInbox.swift').read_text()
assert 'associateVerifiedOriginalInGitHub' in inbox
# Buffer requires a VERIFIED public GitHub original *after* approval;
# a Sites published receipt is not evidence the X publisher can read it.
assert 'response.appVerified == true' in inbox and 'response.sitesVerified == true' in inbox
assert '_ = try await associateVerifiedOriginalInGitHub(item, using: github)' in inbox
assert 'Aprobada en APP/Site y asociada en GitHub para X.' in inbox
assert 'Aprobada en APP/Site, pero falta el espejo IA para X:' in inbox
assert 'completedIDs.insert(item.id)' in inbox
assert 'restore(item)' in inbox
assert 'revision >= 0,  // READY news can legitimately be revision 0.' in auth
assert 'images.removeAll { $0.id == item.id }' in inbox
assert 'original.starts(with: [137, 80, 78, 71, 13, 10, 26, 10])' in inbox
assert 'item.identity.rasterSHA256' in inbox
assert 'static let maximumVisible = 20' not in inbox
assert '2026-11-06T08:43:00.000Z' not in inbox
assert 'let items = ApprovalInboxScope.visible(received)' in inbox
assert 'readyNews.contains(episode)' not in inbox
assert 'assignedAI' not in inbox
assert 'guard seen.insert(key).inserted else { return false }' in inbox
assert 'return pending && inScope' not in inbox
assert 'Todas las imágenes originales pendientes recibidas' in inbox
assert 'let key = identity.project + ":" + episode' in inbox
assert 'page.hasMore == true' in inbox and 'nextCursor' in inbox
# Build86: full URL includes the fixed /api/image-inbox prefix.
# The allowlist validates the *relative* route after dropping that prefix.
assert 'components.path.hasPrefix(base.path + "/")' in auth
assert 'let route = String(components.path.dropFirst(base.path.count))' in auth
assert 'let validPage = route == "/v1/images"' in auth
assert 'route.range(of: "^/v1/images(?:/[a-f0-9]{64}/(?:original|decision))?$"' in auth
assert 'components.host == base.host' in auth
assert 'route.hasSuffix("/original") && method == "GET"' in auth
assert 'route.hasSuffix("/decision") && method == "POST"' in auth
assert 'let validPage = components.path == "/v1/images"' not in auth
assert 'seenCursors.insert(cursor).inserted' in inbox
assert 'editorialAt: String?' in inbox
assert 'if $0.createdAt != $1.createdAt { return $0.createdAt > $1.createdAt }' in inbox
assert 'return $0.id > $1.id' in inbox
assert 'func currentImageApprovalTrendEpisodes() async throws' in auth
assert 'if action == "approve" && [404, 503].contains(status)' in inbox
assert 'holdUnconfirmed(item, action: action' in inbox
assert 'if [401, 403, 409, 422].contains(status)' in inbox
assert 'imagen ya no está en Listas' not in inbox.lower()
# 0.4.86 preserves the complete 0.4.84 codebase and fixes the blank
# private inbox caused by a live Top 30 fetch or stale Listas constraints.
assert 'return ["pending", "pending_approval"].contains(' in inbox
assert 'currentTop30.contains(episode)' not in inbox
assert 'try await github.currentImageApprovalTrendEpisodes()' not in inbox
assert 'let supportsPagination = page.hasMore != nil' in inbox
assert 'incomplete = true' in inbox
assert 'Consulta parcial:' in inbox
assert inbox.count('images = ready') == 1
assert 'Consultando imágenes privadas…' in inbox
assert 'Todas las imágenes originales pendientes recibidas' in inbox
assert 'previousListasAt: Date? = nil' in store
assert 'listasHistory' in store
assert 'Anterior en Listas:' in dashboard
assert 'listasRemovalScrollRevision += 1' in store
assert 'quickNavigationID = UUID()' in dashboard
assert '.onChange(of: store.listasRemovalScrollRevision)' in dashboard
print("NATIVE_BUILD97_FULL_BASE_LISTAS_INBOX_REGRESSION_OK")
print("NATIVE_HISTORIC_MANUAL_IMAGE_AND_APPROVAL_RECOVERY_OK")

# Build76: Relations browse current Top30 first, not 12/24h news first.
relations_policy = (root / 'TTActualidad' / 'EditorialRelations.swift').read_text()
relations_view = (root / 'TTActualidad' / 'EditorialRelationsView.swift').read_text()
assert 'newsForTrend(' in relations_policy
assert 'newsMentionsTrend(' in relations_policy
assert '-7 * 24 * 3600' not in relations_policy
assert 'scopedTrendNewsSection' in relations_view
assert 'bufferPendingHide.v2' in (root / 'TTActualidad/BufferPublishTracker.swift').read_text()
assert 'Relaciones por revisar' not in dashboard
assert 'min(5, limit)' in relations_policy
assert 'Tendencias del Top 30' in relations_view
assert 'trendCard(rank: index + 1' in relations_view
assert 'Section("Ventana de noticias")' not in relations_view
assert 'func currentImageApprovalTrendEpisodes() async throws' in auth
print('NATIVE_TOP30_SEVEN_DAY_FIVE_NEWS_RELATIONS_OK')

# Build78: do not silently treat a missing 7-day history as zero matches.
assert 'private func readPublicEditorialJSON(_ path:' in auth
assert 'readPublicEditorialJSON("telegram/editorial-processing.json")' in auth
assert 'readPublicEditorialJSON("pilot/ttactualidad-publication-events.json")' in auth
assert 'readPublicEditorialJSON("ttittulares/prepared.json")' in auth
assert 'readPublicEditorialJSON("ttittulares/status.json")' in auth
assert 'readPublicEditorialJSON("trends/site-top30-current.json")' in auth
assert 'Noticias del historial recuperadas:' in relations
assert 'El catálogo histórico no devolvió noticias' in relations
assert 'outcome = store.actionMessage' in actions
assert 'La ficha del iPhone no considera esta tendencia dentro de Listas' in actions
assert 'case .pending:' in actions and 'Orden sin confirmar:' in actions
assert '"trends/site-top30-current.json"' in store
assert 'let siteEpisode = siteByName[key] ?? [:]' in store
assert 'let siteID = siteExplained ? str(siteEpisode, "editorial_id")' in store
assert 'inListas: readyNames.contains(key) || siteExplained' in store
print("NATIVE_0466_RELATIONS_HISTORY_LISTAS_FEEDBACK_OK")

# Build79: trend-first matching must not run inside each DisclosureGroup refresh.
assert 'indexedMatches: [String: [EditorialRelationEndpoint]]' in relations_view
assert 'private func rebuildRelationIndex()' in relations_view
assert 'indexedMatches[trendKey(rank: rank, name: name)] ?? []' in relations_view
assert 'String(associated) + "/" + String(related.count)' in relations_view
assert 'EditorialRelationsPolicy.effectivePairStates(' in relations_view
assert 'Ya relacionada · guardada en el Site' in relations_view
assert 'Relación confirmada por el servidor' in relations_view
assert 'final class EditorialRelationCountsStore' in relations_view
assert 'EditorialRelationsPolicy.confirmedCount(' in relations_view
assert 'saveTrendChanges(' in relations_view
assert 'Guardar " + String(changes.count)' in relations_view
assert 'private func confirmedCount(' in relations_view
assert 'private func changesForTrend(' in relations_view
assert 'private func postDecision(news:' in relations_view
assert 'Button(action == "link" ?' not in relations_view
assert 'func saveTrendChanges(' in relations_view
assert 'await load(using: github)' in relations_view
assert 'pageDiagnostics = "Servidor: "' in inbox
assert 'Servidor: " + String(received.count)' in inbox
assert 'hidesFromListas(project: "ttittulares"' in dashboard
assert 'hidesFromListas(project: "ttendencias"' in dashboard
assert 'buffer.stagePublish(project: project' in actions
assert 'func stagePublish(project:' in (root / 'TTActualidad/BufferPublishTracker.swift').read_text()
assert 'media_type: String?' in (root / 'TTActualidad/BufferPublishTracker.swift').read_text()
assert 'func reload() async {' in inbox
assert 'inListas: readyNames.contains(key) || siteExplained' in store
print("NATIVE_0467_TOP30_ONE_SAVE_PER_TREND_AND_INBOX_DIAGNOSTICS_OK")

# Build86: exact ID/revision always selectable, receipts remain authoritative.
actions = (root / 'TTActualidad' / 'EditorialActionPanels.swift').read_text()
buffer = (root / 'TTActualidad' / 'BufferPublishTracker.swift').read_text()
assert 'Solo consulta · identidad de Sites pendiente' not in relations_view
assert 'Guardar no disponible: falta identidad editorial del servidor.' not in relations_view
assert 'let selectable = trend != nil' in relations_view
assert 'guard let desired = pendingSwitches[pairKey(news, trend)]' in relations_view
assert 'episodeFingerprint: String?' in relation_models
assert 'episodeFingerprint.isEmpty ?' in relation_models
assert 'episodeFingerprint: "", title: row.name' in relations_view
assert 'String(associated) + "/" + String(related.count)' in relations_view
assert 'EditorialRelationsPolicy.effectivePairStates(' in relations_view
assert 'Ya relacionada · guardada en el Site' in relations_view
assert 'Relación confirmada por el servidor' in relations_view
assert 'final class EditorialRelationCountsStore' in relations_view
assert 'EditorialRelationsPolicy.confirmedCount(' in relations_view
assert 'snapshot = nil' in relations_view
assert 'buffer.latestReceipt(' in actions
assert 'project: project, id: editorialID, revision: revision' in actions
# The manual status button is hidden, not the verified ledger, background
# reconciliation, durable sent tombstones, or Buffer publisher.
assert 'Comprobar estado de Buffer' not in actions
assert 'buffer.latestReceipt(' in actions and 'buffer.stagePublish(' in actions
assert 'func latestReceipt(project:' in buffer
# A verified Buffer "sent" must never resurface after transient refresh or
# process restart. Only the exact editorial revision becomes a tombstone.
assert 'TTActualidad.bufferConfirmedSent.v1' in buffer
assert 'confirmedSentKeys.contains(key)' in buffer
assert 'let merged = confirmedSentKeys.union(confirmed)' in buffer
assert 'UserDefaults.standard.set(Array(merged).sorted()' in buffer
assert 'alreadySent(project: project, id: id, revision: revision)' in buffer
assert 'Publicado en X y retirado de Listas (recibos confirmados)' in actions
print('NATIVE_0468_BUFFER_STATUS_AND_NO_FAKE_RELATION_SELECTION_OK')

# Build89: per-trend button is the ONLY primary trend relations route;
# history lookup is scoped to the opened ID/revision and has no other filter.
assert '"point.3.connected.trianglepath.dotted"' in actions
assert 'relationCounts.counts(trendID: editorialID' in actions
assert 'EditorialRelationCountsStore.shared' in actions
assert 'scope: EditorialRelationsScope(' in actions
assert '"Relaciones por revisar"' not in dashboard
assert 'private var scopedTop30Index' not in relations_view
assert 'let key = trendKey(rank: 0, name: scope.title)' in relations_view
assert 'matches[key] = EditorialRelationsPolicy.newsForTrend(' in relations_view
assert 'name: scope.title, fallbackDates: dates, limit: 5' in relations_view
assert 'newsForTrendIncludingLinked(' in relations_view
assert 'relations: model.snapshot?.items ?? []' in relations_view
assert 'let rank = 0' in relations_view
assert 'let name = scope.title' in relations_view
assert 'listado no' not in relations_view.lower()
assert 'limit: 5' in relations_view
assert 'allNewsChoices.isEmpty' in relations_view
assert 'row["status"] as? String == "READY"' not in auth[
    auth.index('func editorialRelationRecentNews() async throws'):
    auth.index('private func actionReceipt(')]
assert 'TTActualidad.bufferPendingRequestIds.v1' in buffer
assert 'registerPendingRequest(key, requestID: requestID)' in buffer
assert '$0.request_id == requestID' in buffer
assert 'pendingRequestIDs[Self.key(project, id, revision)] != nil' in buffer
assert 'for (key, requestID) in Array(pendingRequestIDs)' in buffer
assert 'confirmedSentKeys.union(confirmed)' in buffer
assert 'UserDefaults.standard.stringArray(forKey: BufferPublishTracker.pendingHideStorageKey)' in buffer
print('NATIVE_BUILD89_SCOPED_RELATIONS_BUFFER_DURABLE_EXACT_REQUEST_OK')

# Build91: no misleading Buffer usage/30d median or a hard publication cap.
quota_policy = (root / "TTActualidad" / "BufferQuotaPolicy.swift").read_text(encoding="utf-8")
assert "recentRate(_ records:" in quota_policy
assert "delta >= 3600" in quota_policy
assert "observedRequestsPerNewPost" in quota_policy
assert "api_quota_history" in (root / "TTActualidad" / "BufferPublishTracker.swift").read_text(encoding="utf-8")

# Build92: experimental iOS manual photo share must NOT alter the original
# X intent, automatic Buffer publishing, or verified image-copy buttons.
manual_share = (root / "TTActualidad" / "TTManualXPhotoShareSheet.swift").read_text(encoding="utf-8")
assert 'quickButton("Publicar en X", "square.and.arrow.up") { publishOnX() }' in actions
assert 'URLComponents(string: "https://twitter.com/intent/tweet")' in actions
assert 'parts?.queryItems = [URLQueryItem(name: "text",' in actions
assert 'quickButton("Publicar en X (F)", "photo.on.rectangle.angled")' in actions
assert actions.count('quickButton("Publicar en X (F)"') == 1
assert 'Task { await prepareManualXPhotoShare() }' in actions
assert 'let candidates = [aiPhotoURL, archivePhotoURL].compactMap { $0 }' in actions
assert 'manualXPhotoShare = TTManualXPhotoShare(text: draftText, image: image)' in actions
assert 'TTManualXPhotoShareSheet(text: share.text, image: share.image)' in actions
assert 'UIActivityViewController(' in manual_share
assert 'activityItems: [image, text]' in manual_share
assert 'UIPasteboard.general.string = draftText' in actions
assert 'No se ha publicado nada.' in actions
assert 'quickButton("Publicar directo · Buffer", "paperplane.fill")' in actions
assert 'quickButton("Copiar F Archivo", "photo")' in actions
assert 'quickButton("Copiar Foto IA", "sparkles.rectangle.stack")' in actions
assert 'Comprobar estado de Buffer' not in actions
print("NATIVE_BUILD92_MANUAL_X_PHOTO_SHARE_BUFFER_UI_NO_REGRESSION_OK")

# Build93: one-tap manual declaration after the working iOS X(F) photo share.
# No additional confirmation, no Buffer dispatch, no modifications to X text intent.
assert 'quickButton("Publicar en X", "square.and.arrow.up") { publishOnX() }' in actions
assert 'quickButton("Publicar en X (F)", "photo.on.rectangle.angled")' in actions
assert 'recordManualXPhotoPublished()' in actions
assert 'private func recordManualXPhotoPublished()' in actions
assert 'submit("published")' in actions
assert 'if xPhotoSharedEpisode != nil' not in actions
assert 'intent == "xPhotoPublished"' not in actions
assert 'confirmManualXPhotoPublished' not in actions
assert 'xPhotoSharedEpisode = TTManualXSharedEpisode(' in actions
assert 'share in' in actions and 'TTManualXPhotoShareSheet(text: share.text, image: share.image)' in actions
assert 'URLComponents(string: "https://twitter.com/intent/tweet")' in actions
assert 'Comprobar estado de Buffer' not in actions
print("NATIVE_BUILD93_ONE_TAP_X_PHOTO_EDITORIAL_PUBLISHED_OK")

# Build100 supersedes build95's optimistic removal: the card remains
# stable while the POST is in flight, and an explicit rejection is inline.
# The serial task queue and original identity validation are retained.
inbox = (root / "TTActualidad" / "ImageApprovalInbox.swift").read_text(encoding="utf-8")
assert 'static let shared = ApprovalInboxModel()' in inbox
assert 'private var decisionTail: Task<Void, Never>?' in inbox
assert 'processingIDs.insert(item.id)' in inbox
assert 'images.removeAll { $0.id == item.id }' in inbox
assert 'images.removeAll { $0.id == item.id }' in inbox[
    inbox.index('func decide(_ item: PendingImage'):
    inbox.index('private func persistDecision(_ item: PendingImage')
]
assert 'await previous?.value' in inbox
assert 'await persistDecision(item, action: action, using: github)' in inbox
assert 'func decide(_ item: PendingImage, action: String, using github: GitHubEditor) {' in inbox
assert 'model.decide(item, action: "approve", using: github)' in inbox
assert 'model.decide(item, action: "reject", using: github)' in inbox
assert 'model.actionID' not in inbox
assert 'response.appVerified == true' in inbox and 'response.sitesVerified == true' in inbox
assert 'restore(item)' in inbox
assert 'private func associateVerifiedOriginalInGitHub' in inbox
assert 'let (original, result) = try await github.privateImageInboxRequest(' in inbox
assert 'SHA256.hash(data: original)' in inbox
assert 'let ready = items.filter {' in inbox
assert 'approvalID' not in inbox
# Build95: keep Buffer quota tiny by default, without losing any detail.
assert '@State private var quotaDetailsExpanded = false' in dashboard
assert 'Label("CUOTA BUFFER API GLOBAL", systemImage: "chart.pie")' in dashboard
assert 'if quotaDetailsExpanded {' in dashboard
assert 'quotaDetailsExpanded.toggle()' in dashboard
assert ' solicitudes")' in dashboard
assert 'Text("30 DÍAS MÓVILES")' in dashboard
# Live updates must not depend on an active editorial queue alone.
assert 'needsFastProgress ? 45 : 180' in dashboard
assert 'applicationState == .active' in dashboard
assert 'markLiveCountsUnavailable()' in store
assert 'for activity in activities {' in store
assert 'previous.partialData = true' in store
assert 'previous.partialData = true' in widget_source
assert 'staleDate: Date()' in widget_source
assert 'checkedAt: now' in widget_source
print("NATIVE_BUILD95_LIVE_REFRESH_AND_BUFFER_COLLAPSE_OK")
print("NATIVE_BUILD95_INSTANT_INBOX_PENDING_OR_ROLLBACK_OK")

# Build96: a missing private Site snapshot must not grey out the exact-ID
# manual Save button when verified GitHub news have been selected. Only an
# in-flight request disables submission. POST is still authenticated by Site,
# and a relation is not confirmed until a fresh server GET shows it.
relation_screen = (root / "TTActualidad" / "EditorialRelationsView.swift").read_text(encoding="utf-8")
scope_start = relation_screen.index("private var scopedTrendNewsSection:")
scope_end = relation_screen.index("private var relationList:", scope_start)
scoped_save = relation_screen[scope_start:scope_end]
assert 'if !changes.isEmpty {' in scoped_save
assert '.disabled(model.saving)' in scoped_save
assert '.disabled(model.saving || model.snapshot == nil)' not in scoped_save
assert 'result.confirmedKeys' in scoped_save
assert '.tint(.orange)' in scoped_save
assert 'Las selecciones son provisionales' in scoped_save
assert 'guard status == 200' in relation_screen
assert 'EditorialRelationsPolicy.persisted(' in relation_screen
assert 'commands[key] ?? UUID()' in relation_screen
assert 'siteRoot' not in scoped_save
assert 'No se pudo consultar el estado remoto. Puedes marcar y pulsar Guardar' in relation_screen
print("NATIVE_BUILD96_RELATIONS_SAVE_WITHOUT_SNAPSHOT_GET_REGRESSION_OK")

# Exact image decisions survive app termination and do not repeat after
# a successful authenticated server acceptance with a delayed X mirror.
assert 'AcceptedReceipt: Codable' in inbox
assert 'UserDefaults.standard.data(forKey: acceptedKey)' in inbox
assert 'UserDefaults.standard.set(data, forKey: acceptedKey)' in inbox
assert 'private func accepted(_ item: PendingImage)' in inbox
assert 'accepted($0)' in inbox
assert 'markAccepted(item, state: response.state)' in inbox
assert 'markAccepted(item, state: "published_unverified")' in inbox
assert 'Aprobación aceptada por el servidor' in inbox
assert 'response.appVerified == true' in inbox and 'response.sitesVerified == true' in inbox
assert 'No se repetirá la aprobación' in inbox
assert 'associateVerifiedOriginalInGitHub(item, using: github)' in inbox
assert 'restore(item)' in inbox
print("TT_IMAGE_APPROVAL_PERSISTENT_IDEMPOTENCY_BUILD98_OK")

# Build99: the page cursor must yield a single coherent view; a partial GET
# is NOT an empty inbox. Ambiguous approval results are held for manual review
# and never re-submitted automatically. The old build98 idempotency remains.
assert 'feedVerified = false' in inbox
assert 'feedVerified = true' in inbox
assert 'guard !incomplete else {' in inbox
assert inbox.count('images = ready') == 1
assert 'images = ApprovalInboxScope.visible(received)' not in inbox
assert 'Se conserva la última vista' in inbox
assert 'struct UnconfirmedDecision: Codable, Identifiable' in inbox
assert 'TTActualidad.privateImageInbox.unconfirmed.v1' in inbox
assert 'func reopenUnconfirmed(_ id: String)' in inbox
assert 'holdUnconfirmed(item, action: action' in inbox
assert 'No se considera publicada ni se reenvía sola.' in inbox
assert 'Section("Decisiones sin confirmación (" +' in inbox
assert 'model.reopenUnconfirmed(record.id)' in inbox
assert '.disabled(!model.feedVerified ||' in inbox
assert '["approved_awaiting_publication", "published"]' in inbox
assert 'response.appVerified == true' in inbox
assert 'response.sitesVerified == true' in inbox
project = (root / 'project.yml').read_text(encoding='utf-8')
assert project.count('0.4.92') == 4
assert project.count('"117"') == 4
print("TT_IMAGE_INBOX_BUILD99_STABLE_SNAPSHOT_AND_UNCONFIRMED_DECISIONS_OK")


# Ingest retries may return the same PNG under another receipt ID.
# Dedupe only identical raster+editorial episode, never by title alone.
assert 'acceptedReceipts.values.contains { receipt in' in inbox
assert 'unconfirmedDecisions.values.contains { record in' in inbox
assert 'receipt.rasterSHA256 == item.identity.rasterSHA256' in inbox
assert 'receipt.episode == episodeKey(item)' in inbox
print("TT_IMAGE_INBOX_BUILD99_IDENTICAL_RASTER_EPISODE_NO_REINSERT_OK")

# Build99: many images must not arbitrarily evict an on-screen preview.
assert 'private let previewLimit = 64' in inbox
assert 'kCGImageSourceThumbnailMaxPixelSize: 640' in inbox
assert 'previewOrder.append(item.id)' in inbox
assert 'previews.keys.first' not in inbox
print("TT_IMAGE_INBOX_THUMBNAIL_CACHE_STABLE_BUILD99_OK")

# Build102: accepting/rejecting advances instantly. A hard 4xx is NOT
# restored into the active queue (the reported bounce). Keep the exact PNG in
# a persisted, manually reopenable error section; ambiguous results remain
# separately labeled. Neither path automatically retries or fakes approval.
assert 'private func restore(_ item: PendingImage)' in inbox
decide_source = inbox[inbox.index('func decide(_ item: PendingImage'):
                      inbox.index('private func persistDecision(_ item: PendingImage')]
assert 'images.removeAll { $0.id == item.id }' in decide_source
assert 'processingIDs.insert(item.id)' in decide_source
assert 'processingIDs.insert(item.id)' in decide_source
assert 'holdUnconfirmed(item, action: action' in inbox
assert 'restore(item)' in inbox
assert 'restore(item)' in inbox
assert 'private func restore(_ item: PendingImage)' in inbox
assert 'struct UnconfirmedDecision: Codable, Identifiable' in inbox
assert 'holdUnconfirmed(item, action: action' in inbox
assert 'saveUnconfirmed()' in inbox
assert 'model.reopenUnconfirmed(record.id)' in inbox
assert 'Section("Decisiones sin confirmación (" +' in inbox
assert 'Button("Volver a revisar en la bandeja")' in inbox
assert 'let keys = Set(ready.map(\\.id))' in inbox
assert '!completedIDs.contains($0.id)' in inbox
assert 'if action == "approve" && [404, 503].contains(status)' in inbox
assert 'holdUnconfirmed(item, action: action' in inbox
assert 'markAccepted(item, state: response.state)' in inbox
print("TT_IMAGE_INBOX_BUILD104_BASE_BUILD99_RESTORED_OK")

# Build104: ActivityKit Listas count parity with the VISIBLE app cards:
# verified editorial closure + Buffer reservation/sent state. Never show
# raw prepared/explained count while a Buffer dispatch hides the card.
live_intent = (root / 'Shared/RefreshLiveCountsIntent.swift').read_text()
live_counts = (root / 'Shared/LiveListasCountsPolicy.swift').read_text()
buffer_tracker = (root / 'TTActualidad/BufferPublishTracker.swift').read_text()
assert 'pilot/ttactualidad-buffer-posts.json' in live_intent
assert 'LiveListasCountsPolicy.hiddenKeys' in live_intent
assert 'LiveListasCountsPolicy.visible(' in live_intent
assert 'rewrite_pending' in live_intent
assert 'latestNewsStatus[id]' in live_intent
assert '"reserved", "unknown", "pending", "sent"' in live_counts
assert 'project + ":" + id + ":r" + String(revision)' in live_counts
assert 'static let shared = BufferPublishTracker()' in buffer_tracker
assert '@StateObject private var buffer = BufferPublishTracker.shared' in dashboard
assert '.onChange(of: buffer.change)' in dashboard
assert 'refreshLiveCountsAfterBufferChange()' in dashboard
assert 'refreshLiveCountsAfterBufferChange() async' in store
assert 'newsReady: newsVisible.count' in store
assert 'trendsReady: trendsVisible.count' in store
assert 'buffer.hidesFromListas(project: "ttittulares"' in store
assert 'buffer.hidesFromListas(project: "ttendencias"' in store
print("TT_LIVE_ACTIVITY_BUILD104_LISTAS_PARITY_OK")



# Performance regression: Buffer polling must not re-render Listas/Live Activity
# on byte-identical ledgers. Preserve verified ledger and publication protections.
buffer_perf = (root / "TTActualidad/BufferPublishTracker.swift").read_text(encoding="utf8")
assert "private var blockingPostKeys = Set<String>()" in buffer_perf
assert "private var lastVerifiedLedgerData: Data?" in buffer_perf
assert "blockingPostKeys.contains(key)" in buffer_perf
assert "blockingPostKeys.contains(Self.key(project, id, revision))" in buffer_perf
assert "if data == lastVerifiedLedgerData" in buffer_perf
assert "lastVerifiedLedgerData = data" in buffer_perf
assert "confirmedSentKeys.union(confirmed)" in buffer_perf
assert "pendingRequestIDs" in buffer_perf
assert "change += 1  // A changed verified ledger" in buffer_perf
print("TT_BUFFER_UI_PERFORMANCE_B103_GUARDS_OK")

# Listas performance: index only matching queue revisions and terminal decisions.
# Keep timestamps and revision-sensitive closureApplies() intact.
store_perf = (root / "TTActualidad/EditorialStore.swift").read_text(encoding="utf8")
assert "newestActiveRevisionByID" in store_perf
assert "terminalDecisionsByID" in store_perf
assert 'if (newestActiveRevisionByID[id] ?? Int.min) > rev' in store_perf
assert '(terminalDecisionsByID[id] ?? []).contains(where: closureApplies)' in store_perf
assert 'oldRev != rev { return oldRev > rev }' in store_perf
assert 'closedAt!.timeIntervalSince(explained) < -60' in store_perf
assert "previousListasAt" in store_perf
print("TT_LISTAS_INDEXED_BUILD104_PERF_GUARDS_OK")

# Guard timestamp caching against unbounded retention or date-precedence changes.
assert "NSCache<NSString, NSDate>" in store_perf
assert "cache.countLimit = 8192" in store_perf
assert "parsedISODates.object(forKey: text as NSString)" in store_perf
assert "fractional.date(from: text) ?? standard.date(from: text)" in store_perf
assert "parsedISODates.setObject(date as NSDate" in store_perf
print("TT_IOS_TIMESTAMP_PARSE_CACHE_B103_OK")

# SwiftUI responsiveness: model assembly must run on an isolated worker while
# final receipt reconciliation, tombstones, overlays and Published state remain
# on the main actor. These are structural checks, not device latency benchmarks.
assert "let built = await Task.detached(priority: .userInitiated)" in store_perf
assert "return EditorialBuiltSnapshot(snapshot: EditorialSnapshot(" in store_perf
assert "canonicalSnapshot = applyConfirmedTerminals(built.snapshot)" in store_perf
assert "private struct EditorialBuildInputs: @unchecked Sendable" in store_perf
assert "private struct EditorialBuiltSnapshot: @unchecked Sendable" in store_perf
assert "private nonisolated static func buildTop30(" in store_perf
assert "private nonisolated static func buildTrendListas(" in store_perf
print("TT_IOS_DETACHED_SNAPSHOT_BUILD104_GUARDS_OK")

# Swift 6 isolation warnings from the detached path must remain addressed.
assert 'private nonisolated static let closed: Set<String>' in store_perf
print('TT_IOS_DETACHED_STATIC_ISOLATION_GUARDS_OK')


# Build105 is based strictly on optimized build104, never on build102.
# Preserve build104 performance checks above and test this additive fix.
pending_policy = (root / "TTActualidad/EditorialPendingPolicy.swift").read_text(encoding="utf8")
assert 'quickButton(isPendingTrend ? "Quitar" : "Quitar de Listas"' in actions
assert 'request(isPendingTrend ? "retire" : "deleted")' in actions
assert 'role: ["deleted", "discard", "retire"].contains(intent)' in actions
assert '¿Quitar esta tendencia de Pendientes?' in actions
assert 'decision == "retire" ? "Quitar de Pendientes' in auth
assert '["deleted", "discard", "published"].contains(action.decision)' in store
assert 'if action.decision == "retire"' in store
assert 'trends/pending-retirements.json' in store
assert 'TrendPendingRemovalPolicy.isVisible(' in store
assert 'func showInPendientes(_ item: TrendItem)' in store
assert '.filter { store.showInPendientes($0) }' in dashboard
assert 'private var isPendingTrend: Bool' in actions
assert 'enum TrendPendingRemovalPolicy' in pending_policy
assert 'CURRENT_PROJECT_VERSION: "117"' in project
assert project.count('0.4.92') == 4
print("TT_ACTUALIDAD_IOS_104_PLUS_PENDING_REMOVE_BUILD105_OK")

# Build108: isolated V2-only Top30, no cross-system mutation or false receipts.
fallback = (root / "TTActualidad/V2TrendsFallback.swift").read_text(encoding="utf8")
assert 'V2TrendsFallbackView(feed: v2Trends)' in dashboard
assert 'store.section == .trends' in dashboard
assert 'feature/ttactualidad-v2-clean' in fallback
assert 'v2/ttendencias/state/web-top30.json' in fallback
assert 'v2/ttendencias/state/editorial-queue.json' in fallback
assert 'trv2-[0-9a-f]{24}' in fallback
assert 'imageURL(for id: String, revision: Int' in fallback
assert 'imageRevision == revision' in fallback
assert 'isCached = true' in fallback
assert 'Copiar REI-T' in fallback
assert 'Copiar orden editorial' in fallback
assert 'Las decisiones privadas de V2 no se ejecutan aquí.' in fallback
assert 'enum V2MobileRePrompt' in fallback
assert 'TT_ACTUALIDAD_V2_REI_T_GITHUB_V1' in fallback
assert 'TT_V2_MOBILE_RE_REQUEST_V1' in fallback
assert 'issue EXCLUSIVO #538' in fallback
assert 'source_comment_id' in fallback
assert 'if item.isExplained { return V2MobileRePrompt.build(item) }' in fallback
for forbidden in ('github.decide(', 'github.request(', 'buffer.publish(',
                  'workers.dev', '/api/re-explain'):
    assert forbidden not in fallback, forbidden
assert 'CURRENT_PROJECT_VERSION: "117"' in project
assert project.count('0.4.92') == 4
print("TT_ACTUALIDAD_IOS_V2_READONLY_FALLBACK_BUILD108_OK")
print("TT_ACTUALIDAD_IOS_V2_REI_T_GITHUB_OUTBOX_CONTRACT_OK")

# Build108: manual X share uses the existing native image+text sheet and
# extracts only an X-ready short caption, never auto-posts or edits V2.
assert 'enum V2TrendXDraft' in fallback
assert 'social_post' in fallback
assert 'let headings = ["explicación principal"' in fallback
assert 'action("Publicar en X · foto"' in fallback
assert 'TTManualXPhotoShareSheet(text: share.text, image: share.image)' in fallback
assert 'UIPasteboard.general.string = draft' in fallback
assert 'manualXPhotoShare = TTManualXPhotoShare(text: draft, image: photo)' in fallback
assert 'let photo = UIImage(data: data)' in fallback
assert 'Solo tú puedes pulsar Publicar.' in fallback
assert 'TTActualidadXPost.payload(editorial: editorial, news: false, permanentURL: permanentURL)' in fallback
assert 'action("P-X"' in fallback
assert 'action("BUS-X"' in fallback
assert 'https://x.com/intent/tweet' in fallback
assert 'https://ttactualidad.rainyraven22.chatgpt.site/tendencias/' in fallback
assert 'guard V2TrendFeed.validID(trendID)' in fallback
assert '!feed.isCached && item.status == "explicada"' in fallback
assert 'no se registra PU' in fallback
print("TT_ACTUALIDAD_IOS_V2_MANUAL_X_PHOTO_BUILD108_OK")

# Native V2 must display the same compact text as its X composer.
assert 'V2NativeComposer.display(item)' in fallback
assert 'nativeV2 ? V2NativeComposer.post(item)' in fallback
assert 'Copiar prompt BOL' in native_dashboard
assert 'V2MobileBulletinPrompt.build' in native_dashboard

original = (root / "TTActualidad/V2OriginalSession.swift").read_text(encoding="utf8")
assert 'V2TrendsFallbackStore(original: session)' in native_dashboard
assert 'SecureField("Contraseña de V2"' in native_dashboard
assert '"/api/login"' in original and '"/api/me"' in original
assert '"/api/state/web-top30.json"' in original
assert '"/api/marks"' in original and '"/api/publication-count"' in original
assert 'completionHandler(nil)' in original
assert 'URLSessionConfiguration.ephemeral' in original
assert 'let snapshot = try await read()' in original
assert 'TTActualidadV2Fallback' in fallback

assert 'V2OriginalNewsPanel(session: original)' in native_dashboard
assert '/api/news-master' in original
assert 'SHA256.hash(data: data)' in original
assert 'V2OriginalTrendImage(session: session, item: item)' in fallback

assert 'func trendAction(' in original
assert 'func newsAction(' in original
assert 'submitted.insert(key)' in original
assert '"/api/image-visibility"' in original
assert '"/api/trend-image-retry"' in original

assert '"/api/incident-rex"' in original
assert '"/api/news-master-image/"' in original
assert 'func newsImage(' in original

assert 'func saveManualImage(' in original
assert '"/api/manual-image-ticket"' in original
assert 'V2ManualImageRecord.digest(data)' in original
assert 'readback[key] == record' in original
assert 'V2ManualImageSheet(session: session' in fallback

assert 'func checkConnection()' in original
assert 'LCOOKIE' in original and 'LSESSION' in original
assert 'Comprobar conexión (sin contraseña)' in native_dashboard
