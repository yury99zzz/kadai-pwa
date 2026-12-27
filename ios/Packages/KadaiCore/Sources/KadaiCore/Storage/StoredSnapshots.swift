import Foundation

/// 同期で端末に残した内容を、圏外でも画面に出すために読む。
extension LocalDatabase {
    /// 自分の授業の休講・補講・教室変更
    public func classNotices() throws -> [ClassNotice] {
        try stored([ClassNotice].self, "class_notices_json") ?? []
    }

    /// 大学からのお知らせの一覧（本文は含まない）
    public func portalMessages() throws -> [PortalMessage] {
        try stored([PortalMessage].self, "portal_messages_json") ?? []
    }

    public func patchNotes() throws -> [PatchNote] {
        try stored([PatchNote].self, "patch_notes_json") ?? []
    }

    /// 今のQの時間割。まだ同期していなければ nil
    public func weekTimetable() throws -> WeekTimetable? {
        guard let json = try meta("timetable_json"), json != "null" else { return nil }
        return try KadaiJSON.decoder.decode(WeekTimetable.self, from: Data(json.utf8))
    }

    private func stored<T: Decodable>(_ type: T.Type, _ key: String) throws -> T? {
        guard let json = try meta(key) else { return nil }
        return try KadaiJSON.decoder.decode(type, from: Data(json.utf8))
    }
}
