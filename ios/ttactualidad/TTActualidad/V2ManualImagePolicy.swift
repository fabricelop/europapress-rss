import Foundation
import CryptoKit
import UIKit
import SwiftUI
import UniformTypeIdentifiers

struct V2ManualImageRecord: Decodable, Equatable {
    let trend_id: String
    let revision: Int
    let sha256: String
    let mime: String
    let image_url: String

    static let site = "https://ttactualidad.rainyraven22.chatgpt.site"
    static let suffixes = ["image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"]
    var key: String { trend_id + ":" + String(revision) }
    var valid: Bool {
        guard V2TrendFeed.validID(trend_id), (1...100000).contains(revision),
              sha256.range(of: #"^[a-f0-9]{64}$"#, options: .regularExpression) != nil,
              let ext = Self.suffixes[mime] else { return false }
        let expected = Self.site + "/images/v2-manual/" + trend_id + "-r" + String(revision) + "-" + String(sha256.prefix(12)) + "." + ext
        return image_url == expected
    }

    static func digest(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    static func format(_ data: Data) -> String? {
        guard (10_000...8_388_608).contains(data.count) else { return nil }
        let bytes = [UInt8](data.prefix(12))
        if bytes.starts(with: [137,80,78,71,13,10,26,10]) { return "image/png" }
        if bytes.starts(with: [255,216,255]) { return "image/jpeg" }
        if bytes.count == 12 && Array(bytes[0..<4]) == Array("RIFF".utf8) &&
            Array(bytes[8..<12]) == Array("WEBP".utf8) { return "image/webp" }
        return nil
    }

    struct Catalog: Decodable {
        let schema_version: Int
        let images: [V2ManualImageRecord]
    }

    static func catalog(_ data: Data) throws -> [String: V2ManualImageRecord] {
        let value = try JSONDecoder().decode(Catalog.self, from: data)
        guard value.schema_version == 1, value.images.count <= 10_000 else {
            throw V2OriginalSession.Failure.invalidResponse
        }
        var result: [String: V2ManualImageRecord] = [:]
        for row in value.images {
            guard row.valid, result[row.key] == nil else { throw V2OriginalSession.Failure.invalidResponse }
            result[row.key] = row
        }
        return result
    }
}

struct V2ManualImageSheet: View {
    @ObservedObject var session: V2OriginalSession
    let item: V2TrendRecord
    let didSave: () async -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var data: Data?
    @State private var preview: UIImage?
    @State private var choosing = false
    @State private var saving = false
    @State private var message = ""
    @State private var confirm = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Text(item.name).font(.headline)
                    Text("Revisión " + String(item.revision) + " · Solo V2 hasta que autorices Mostrar Imagen.")
                        .font(.caption).foregroundStyle(V2NativeTheme.muted)
                    if let preview { Image(uiImage: preview).resizable().scaledToFit() }
                    Button("Pegar imagen del portapapeles") {
                        if let bytes = UIPasteboard.general.image?.pngData() { select(bytes) }
                        else { message = "No hay una imagen en el portapapeles." }
                    }.buttonStyle(V2NativeChipStyle()).disabled(saving)
                    Button("Elegir archivo de imagen") { choosing = true }
                        .buttonStyle(V2NativeChipStyle()).disabled(saving)
                    Text(message).font(.caption)
                    Button(saving ? "Verificando asociación…" : "Guardar imagen en V2") { confirm = true }
                        .buttonStyle(V2NativeChipStyle()).disabled(data == nil || saving || !session.authenticated)
                }.padding()
            }
            .navigationTitle("Pegar IA")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cerrar") { dismiss() }.disabled(saving)
                }
            }
            .interactiveDismissDisabled(saving)
            .fileImporter(isPresented: $choosing, allowedContentTypes: [.png, .jpeg, .webP]) { result in
                do {
                    let url = try result.get()
                    let access = url.startAccessingSecurityScopedResource()
                    defer { if access { url.stopAccessingSecurityScopedResource() } }
                    let length = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
                    guard (10_000...8_388_608).contains(length) else {
                        message = "El archivo debe tener entre 10 KB y 8 MB."; return
                    }
                    select(try Data(contentsOf: url))
                } catch { message = "No se pudo leer el archivo." }
            }
            .alert("¿Asociar esta imagen a la revisión actual?", isPresented: $confirm) {
                Button("Cancelar", role: .cancel) {}
                Button("Guardar") { Task { await save() } }
            } message: {
                Text("No se publicará en X ni se activará su visibilidad en V1 y RSS.")
            }
        }
    }

    private func select(_ bytes: Data) {
        guard V2ManualImageRecord.format(bytes) != nil, let photo = UIImage(data: bytes) else {
            data = nil; preview = nil
            message = "Usa una imagen PNG, JPEG o WebP válida de 10 KB a 8 MB."
            return
        }
        data = bytes; preview = photo; message = "Imagen preparada; todavía no guardada."
    }

    @MainActor private func save() async {
        guard let data, !saving else { return }
        saving = true
        defer { saving = false }
        do {
            try await session.saveManualImage(item, data: data)
            await didSave()
            dismiss()
        } catch {
            message = "Guardado no confirmado. Cierra y actualiza antes de volver a intentarlo."
        }
    }
}
