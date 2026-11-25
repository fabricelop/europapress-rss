import Foundation

enum V2MobileBulletinPrompt {
    static func build(items: [V2TrendRecord], selected: Set<String>, capturedAt: Date?, now: Date = Date()) -> String? {
        guard let capturedAt, now.timeIntervalSince(capturedAt) >= -30,
              now.timeIntervalSince(capturedAt) <= 2700,
              !selected.isEmpty, selected.count <= 30, items.count == 30,
              Set(items.map(\.id)).count == 30,
              Set(items.map(\.rank)) == Set(1...30),
              selected.isSubset(of: Set(items.map(\.id))) else { return nil }
        let rows = items.filter { selected.contains($0.id) }.sorted { $0.rank < $1.rank }
        guard rows.allSatisfy({ V2TrendFeed.validID($0.id) && $0.revision > 0 }) else { return nil }
        let chosen: [[String: Any]] = rows.map { ["trend_id": $0.id, "revision": $0.revision] }
        guard let data = try? JSONSerialization.data(withJSONObject: chosen, options: [.sortedKeys]),
              let json = String(data: data, encoding: .utf8) else { return nil }
        return """
        TT_V2_BOL_MOBILE_DRAFT_V1 | Boletín manual desde la app de TTActualidad V2. Investigación editorial de las tendencias seleccionadas; no es un recibo de ejecución ni autorización de publicación.

        Repositorio fabricelop/europapress-rss, rama feature/ttactualidad-v2-clean. Selección exacta de ID y revisión: \(json).
        Lee web-top30.json y editorial-queue.json en v2/ttendencias/state, y v2/ttittulares/state/trend-hourly-news.json. Revalida las revisiones y consulta las noticias existentes antes de investigar. No sustituyas las tendencias por otras. Si una revisión ha cambiado, indícalo; no inventes una equivalencia.
        Comprueba el estado de cualquier BOL ya solicitado mediante un canal autorizado, si está disponible. Si está QUEUED o RUNNING o no se puede verificar su estado, no encoles otra solicitud ni modifiques la base de datos.
        Agrupa por acontecimientos y prepara hasta cuatro noticias realmente nuevas o actualizaciones sustanciales de noticias existentes. Conserva el ID y enlace permanente de la noticia que actualizas. No dupliques artículos. Contrasta fechas y hechos con dos fuentes independientes HTTPS por noticia; en partidos terminados, verifica el resultado final. Incluye título, resumen, cuerpo, texto para X, hecho nuevo, fuentes canónicas y los ID exactos de tendencias. Si no hay novedades acreditadas, indica que no hay noticias nuevas. No invoques ImageGen ni publiques.
        Entrega el borrador en este chat. No edites directamente archivos de estado ni escribas D1, no uses un proxy ni un canal no autorizado. La app todavía no tiene circuito de persistencia BOL manual por ChatGPT. Solo si existe una operación oficial autorizada, verificada e idempotente y no hay otro BOL en curso, propón su uso por separado; no afirmes persistencia sin recibo y lectura posterior. Termina indicando claramente BORRADOR NO GUARDADO en V2.
        """
    }
}
