import Foundation

// Pure policy only. A snapshot must come from a trusted, authenticated
// provider; the public GitHub feed and local marks are never such a provider.
enum V2SharedMarkPolicy {
    enum Mark: Equatable { case unknown, marked, unmarked }
    struct Episode {
        let id: String
        let rank: Int
        let enteredAt: Date?
    }
    struct Snapshot {
        let capturedAt: Date
        let marks: [String: Date]
    }

    static func state(for episode: Episode, snapshot: Snapshot?, now: Date,
                      maxAge: TimeInterval = 120) -> Mark {
        guard let snapshot, let entered = episode.enteredAt,
              now.timeIntervalSince(snapshot.capturedAt) >= -30,
              now.timeIntervalSince(snapshot.capturedAt) <= maxAge,
              entered <= snapshot.capturedAt else { return .unknown }
        guard let markedAt = snapshot.marks[episode.id] else { return .unmarked }
        guard markedAt <= snapshot.capturedAt else { return .unknown }
        return markedAt >= entered ? .marked : .unmarked
    }

    static func remaining(_ episodes: [Episode], snapshot: Snapshot?, now: Date) -> Int? {
        guard episodes.count == 30,
              Set(episodes.map(\.id)).count == 30,
              Set(episodes.map(\.rank)) == Set(1...30) else { return nil }
        let states = episodes.map { state(for: $0, snapshot: snapshot, now: now) }
        guard !states.contains(.unknown) else { return nil }
        return states.filter { $0 == .unmarked }.count
    }
}
