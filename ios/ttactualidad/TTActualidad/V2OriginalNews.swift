import Foundation
import SwiftUI
import UIKit

struct V2OriginalNewsPage: Decodable {
    struct Article: Decodable, Identifiable {
        struct Source: Decodable {
            let source: String?
            let title: String?
            let url: String
        }
        let id: String
        let title: String
        let verified_at: String
        let marked_red: Bool
        let published_at: String?
        let origin: String?
        let summary: String?
        let body: String?
        let x_text: String?
        let image_url: String?
        let sources: [Source]
        let url: String

        var stamp: Date? { V2TrendFeed.date(verified_at) }
        var post: String {
            if origin == "trend_hourly" {
                return (x_text ?? title) + "\nhttps://ttactualidad.rainyraven22.chatgpt.site/noticias/" + id
            }
            return title + "\nhttps://ttactualidad.rainyraven22.chatgpt.site/"
        }
    }
    let project: String
    let kind: String
    let observed_at: String?
    let total: Int
    let page: Int
    let pages: Int
    let unmarked_since_last_red: Int
    let items: [Article]

    static func decode(_ data: Data) throws -> Self {
        let result = try JSONDecoder().decode(Self.self, from: data)
        guard result.project == "ttittulares-v2", result.kind == "master_news",
              result.total >= 0, result.pages >= 1, (1...result.pages).contains(result.page),
              result.unmarked_since_last_red >= 0, result.items.count <= 40,
              Set(result.items.map(\.id)).count == result.items.count,
              result.items.allSatisfy({ $0.id.range(of: #"^ttn2-[a-f0-9]{24}$"#, options: .regularExpression) != nil &&
                  !$0.title.isEmpty && $0.title.count <= 500 && $0.stamp != nil }) else {
            throw V2OriginalSession.Failure.invalidResponse
        }
        return result
    }
}

struct V2OriginalNewsPanel: View {
    @ObservedObject var session: V2OriginalSession
    @State private var search = ""
    @State private var expanded: String?
    @State private var confirmation: NewsConfirmation?
    @State private var actionMessage = ""
    @State private var photoShare: TTManualXPhotoShare?
    @State private var preparingPhoto = false
    private struct NewsConfirmation: Identifiable {
        let item: V2OriginalNewsPage.Article
        let action: String
        var id: String { item.id + action }
    }
    @Environment(\.openURL) private var openURL

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            TextField("Buscar por titular o fuente…", text: $search)
                .font(.system(size: 15)).padding(12)
                .background(V2NativeTheme.hex(0x131b27), in: RoundedRectangle(cornerRadius: 10))
                .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(V2NativeTheme.hex(0x354358)))
                .submitLabel(.search)
                .onSubmit { Task { await session.refreshNews(query: search, page: 1) } }
            Button("Buscar") { Task { await session.refreshNews(query: search, page: 1) } }
                .buttonStyle(V2NativeChipStyle()).disabled(session.newsLoading)
            if !actionMessage.isEmpty { Text(actionMessage).font(.caption).foregroundStyle(V2NativeTheme.muted) }
            if let result = session.newsPage {
                Text("\(result.total) noticias").font(.caption).foregroundStyle(V2NativeTheme.muted)
                LazyVStack(spacing: 9) {
                    ForEach(result.items) { item in
                        VStack(alignment: .leading, spacing: 7) {
                            Text(item.title).font(.system(size: 17, weight: .bold))
                            if let stamp = item.stamp {
                                Text("Verificada · " + V2NativeTheme.stamp(stamp))
                                    .font(.caption).foregroundStyle(V2NativeTheme.muted)
                            }
                            if item.origin == "trend_hourly" {
                                Text("Boletín de tendencias").font(.caption).foregroundStyle(V2NativeTheme.muted)
                                if let summary = item.summary { Text(summary).font(.subheadline) }
                                Button(expanded == item.id ? "Cerrar noticia" : "Leer noticia completa") {
                                    expanded = expanded == item.id ? nil : item.id
                                }.buttonStyle(V2NativeChipStyle())
                                if expanded == item.id {
                                    if let body = item.body { Text(body).font(.subheadline).textSelection(.enabled) }
                                    ForEach(Array(item.sources.enumerated()), id: \.offset) { entry in
                                        if let url = URL(string: entry.element.url), url.scheme == "https",
                                           url.user == nil, url.password == nil {
                                            Link(entry.element.source ?? entry.element.title ?? "Fuente", destination: url)
                                                .font(.caption)
                                        }
                                    }
                                }
                            }
                            HStack(spacing: 6) {
                                Button(item.marked_red ? "R 🔴" : "R") {
                                    Task { await perform(item, "red") }
                                }.disabled(session.newsLoading || session.actionBusy)
                                Button("SUPRIMIR") { confirmation = .init(item: item, action: "suppress") }
                                    .disabled(session.newsLoading || session.actionBusy || item.published_at != nil)
                                Button("P-X") {
                                    var components = URLComponents(string: "https://x.com/intent/tweet")
                                    components?.queryItems = [.init(name: "text", value: item.post)]
                                    if let url = components?.url { openURL(url) }
                                }.disabled(item.published_at != nil || session.newsLoading)
                                if item.origin == "trend_hourly" && item.image_url != nil {
                                    Button("P-IA") { Task { await sharePhoto(item) } }
                                        .disabled(item.published_at != nil || session.newsLoading || preparingPhoto)
                                }
                                Button(item.published_at == nil ? "PU" : "PU ✓") {
                                    confirmation = .init(item: item, action: "published")
                                }.disabled(session.newsLoading || session.actionBusy || item.published_at != nil)
                            }.buttonStyle(V2NativeChipStyle(size: 11))
                        }.padding(12).frame(maxWidth: .infinity, alignment: .leading)
                            .background(V2NativeTheme.hex(item.marked_red ? 0x6b1e27 : 0x131b27),
                                        in: RoundedRectangle(cornerRadius: 10))
                    }
                }
                HStack {
                    Button("Anterior") { Task { await session.refreshNews(query: search, page: result.page - 1) } }
                        .disabled(result.page <= 1 || session.newsLoading)
                    Spacer()
                    Text("\(result.page) / \(result.pages)").font(.caption)
                    Spacer()
                    Button("Siguiente") { Task { await session.refreshNews(query: search, page: result.page + 1) } }
                        .disabled(result.page >= result.pages || session.newsLoading)
                }.buttonStyle(V2NativeChipStyle())
            } else {
                Text(session.newsLoading ? "Cargando Noticias…" : session.newsNotice)
                    .font(.subheadline).foregroundStyle(V2NativeTheme.muted)
            }
        }.padding(12)
        .sheet(item: $photoShare) { share in
            TTManualXPhotoShareSheet(text: share.text, image: share.image)
        }
        .onChange(of: session.authenticated) { _, connected in
            if !connected { photoShare = nil }
        }
        .alert(item: $confirmation) { choice in
            Alert(title: Text(choice.action == "suppress" ? "¿Suprimir de V1 y V2?" : "¿Ya publicada en X?"),
                  message: Text(choice.item.title),
                  primaryButton: .default(Text("Confirmar")) {
                      Task { await perform(choice.item, choice.action) }
                  }, secondaryButton: .cancel())
        }
    }

    @MainActor private func sharePhoto(_ item: V2OriginalNewsPage.Article) async {
        guard !preparingPhoto else { return }
        preparingPhoto = true
        defer { preparingPhoto = false }
        do {
            let data = try await session.newsImage(item)
            guard session.authenticated, let photo = UIImage(data: data) else { return }
            UIPasteboard.general.string = item.post
            photoShare = TTManualXPhotoShare(text: item.post, image: photo)
        } catch {
            actionMessage = "No se pudo verificar la imagen. No se ha publicado nada."
        }
    }

    private func perform(_ item: V2OriginalNewsPage.Article, _ action: String) async {
        do {
            try await session.newsAction(item, action: action, query: search)
            actionMessage = "Cambio confirmado en V2."
        } catch { actionMessage = "Resultado no confirmado. Actualiza antes de repetir." }
    }
}

struct V2OriginalTrendImage: View {
    @ObservedObject var session: V2OriginalSession
    let item: V2TrendRecord
    @State private var image: UIImage?
    @State private var unavailable = false

    private var imageIdentity: String {
        [item.id, String(item.revision), String(item.imageAvailable), String(session.authenticated)].joined(separator: ":")
    }

    @ViewBuilder private var imageContent: some View {
            if session.authenticated && item.imageAvailable {
                if let image { Image(uiImage: image).resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius: 12)) }
                else if unavailable { Text("Imagen privada no disponible.").font(.caption) }
                else { ProgressView() }
            }
    }

    var body: some View {
        imageContent.task(id: imageIdentity) {
            image = nil
            unavailable = false
            guard session.authenticated, item.imageAvailable else { return }
            do {
                let data = try await session.trendImage(item)
                guard !Task.isCancelled, session.authenticated, let decoded = UIImage(data: data) else { return }
                image = decoded
            } catch { unavailable = true }
        }.onChange(of: session.authenticated) { _, connected in
            if !connected { image = nil }
        }
    }
}
