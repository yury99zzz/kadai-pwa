import CryptoKit
import Foundation

// MARK: - コース選択

// MARK: - 授業資料（backend/app/schemas.py と一致）

public enum MaterialDocumentKind: String, Codable, Sendable, Equatable, Hashable {
    case textbook
    case unblocked
    case backup
    case material
}

public struct MaterialDocumentRef: Codable, Sendable, Equatable, Hashable, Identifiable {
    public var kind: MaterialDocumentKind
    public var remoteId: Int?
    public var name: String
    public var size: Int?
    public var contentType: String?
    /// 一覧が示す中身の更新日時。保存した版が古いかを見るのに使う（分からなければ nil）
    public var updatedAt: Date?

    public var id: String { cacheKey }

    public init(
        kind: MaterialDocumentKind,
        remoteId: Int? = nil,
        name: String,
        size: Int? = nil,
        contentType: String? = nil,
        updatedAt: Date? = nil
    ) {
        self.kind = kind
        self.remoteId = remoteId
        self.name = name
        self.size = size
        self.contentType = contentType
        self.updatedAt = updatedAt
    }

    public var cacheKey: String {
        switch kind {
        case .textbook:
            if let remoteId { return "textbook-id-\(remoteId)" }
            let digest = SHA256.hash(data: Data(name.utf8))
            let hex = digest.map { String(format: "%02x", $0) }.joined()
            return "textbook-\(hex)"
        case .unblocked, .backup, .material:
            return "\(kind.rawValue)-\(remoteId ?? 0)"
        }
    }

    public var isPDF: Bool {
        if kind == .textbook || kind == .unblocked { return true }
        let lowerName = name.lowercased()
        let lowerType = (contentType ?? "").lowercased()
        return lowerName.hasSuffix(".pdf") || lowerType.contains("pdf")
    }

    /// 全部の保存を待たず、読むページから開けるか。サーバーが一部分だけの読み出し（Range）に応えるものだけ。
    /// Canvas から直接流す資料（.material）は応えない。
    public var opensByPages: Bool { kind != .textbook && kind != .material && isPDF }

    /// 開いた時に、裏で全部を端末に保存するか。従量制の回線では、小さい資料だけ保存する
    public func savesOnOpen(unmetered: Bool) -> Bool {
        guard kind != .textbook else { return false }
        if unmetered { return true }
        guard let size else { return false }
        return size <= 20 * 1024 * 1024
    }

    /// Range 要求の返事の `Content-Range: bytes 0-0/12345` から、全体の大きさを読む
    public static func totalSize(contentRange: String?) -> Int? {
        guard let text = contentRange?.split(separator: "/").last, let total = Int(text), total > 0 else { return nil }
        return total
    }
}

public struct MaterialFile: Codable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var name: String
    public var size: Int?
    public var contentType: String?
    public var updatedAt: Date?
    public var locked: Bool
    public var backupId: Int?

    public init(
        id: Int,
        name: String,
        size: Int? = nil,
        contentType: String? = nil,
        updatedAt: Date? = nil,
        locked: Bool = false,
        backupId: Int? = nil
    ) {
        self.id = id
        self.name = name
        self.size = size
        self.contentType = contentType
        self.updatedAt = updatedAt
        self.locked = locked
        self.backupId = backupId
    }

    public var isPDF: Bool {
        name.lowercased().hasSuffix(".pdf") || (contentType ?? "").lowercased().contains("pdf")
    }

    public var canOpenLesson: Bool {
        isLessonCandidate && (!locked || (isPDF && backupId != nil))
    }

    public var lessonVersion: String {
        var copy = self
        copy.locked = false
        if !isPDF { copy.backupId = nil }
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        let data = (try? encoder.encode(copy)) ?? Data()
        return SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }

    public var isLessonCandidate: Bool {
        let ext = (name as NSString).pathExtension.lowercased()
        return isPDF || ["pptx", "ppt", "pptm", "ppsx"].contains(ext)
            || ext.range(of: "^[a-z][a-z0-9]{1,4}$", options: .regularExpression) == nil
    }

    public var isAccessible: Bool {
        !locked || backupId != nil
    }

    /// バックアップがあれば Canvas ではなくサーバーのコピーを優先する。
    public func toDocumentRef() -> MaterialDocumentRef {
        if let backupId {
            return MaterialDocumentRef(
                kind: .backup,
                remoteId: backupId,
                name: name,
                size: size,
                contentType: contentType,
                updatedAt: updatedAt
            )
        }
        return MaterialDocumentRef(
            kind: .material,
            remoteId: id,
            name: name,
            size: size,
            contentType: contentType,
            updatedAt: updatedAt
        )
    }
}

public struct MaterialGroup: Codable, Sendable, Equatable {
    public var name: String
    public var files: [MaterialFile]

    public init(name: String, files: [MaterialFile]) {
        self.name = name
        self.files = files
    }
}

public struct UnblockedMaterial: Codable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var name: String
    public var size: Int?
    public var updatedAt: Date

    public init(id: Int, name: String, size: Int? = nil, updatedAt: Date) {
        self.id = id
        self.name = name
        self.size = size
        self.updatedAt = updatedAt
    }

    public func toDocumentRef() -> MaterialDocumentRef {
        MaterialDocumentRef(
            kind: .unblocked,
            remoteId: id,
            name: name,
            size: size,
            contentType: "application/pdf",
            updatedAt: updatedAt
        )
    }
}

public struct BackupMaterial: Codable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var name: String
    public var size: Int
    public var backedUpAt: Date

    public init(id: Int, name: String, size: Int, backedUpAt: Date) {
        self.id = id
        self.name = name
        self.size = size
        self.backedUpAt = backedUpAt
    }

    public func toDocumentRef() -> MaterialDocumentRef {
        MaterialDocumentRef(
            kind: .backup,
            remoteId: id,
            name: name,
            size: size,
            contentType: name.lowercased().hasSuffix(".pdf") ? "application/pdf" : nil,
            updatedAt: backedUpAt
        )
    }
}

/// コースごとの、いちばん新しく保存した資料（授業の一覧からすぐ開ける 1 件）。
public struct LatestMaterial: Codable, Sendable, Equatable {
    public var courseId: Int
    public var id: Int
    public var name: String
    public var backedUpAt: Date

    /// サーバーは PDF だけを返す。大きさは分からないので付けない
    public func toDocumentRef() -> MaterialDocumentRef {
        MaterialDocumentRef(
            kind: .backup, remoteId: id, name: name, contentType: "application/pdf", updatedAt: backedUpAt
        )
    }
}

public struct CourseMaterialsResponse: Codable, Sendable, Equatable {
    public var available: Bool
    public var reason: String?
    public var groups: [MaterialGroup]
    public var unblocked: [UnblockedMaterial]
    public var backups: [BackupMaterial]

    public init(
        available: Bool,
        reason: String? = nil,
        groups: [MaterialGroup] = [],
        unblocked: [UnblockedMaterial] = [],
        backups: [BackupMaterial] = []
    ) {
        self.available = available
        self.reason = reason
        self.groups = groups
        self.unblocked = unblocked
        self.backups = backups
    }
}

public struct TextbookInfo: Codable, Sendable, Equatable, Identifiable {
    public var name: String
    public var size: Int
    public var templateId: Int?
    public var lesson: Int?
    public var companion: String?
    public var edition: Int?
    public var isbn: String?
    public var order: Int?

    public var id: String { name }

    public init(name: String, size: Int) {
        self.name = name
        self.size = size
    }

    public func toDocumentRef() -> MaterialDocumentRef {
        MaterialDocumentRef(
            kind: .textbook,
            remoteId: templateId,
            name: name,
            size: size,
            contentType: "application/pdf"
        )
    }
}

// MARK: - シラバス検索・詳細

public struct SyllabusPlanItem: Codable, Sendable, Equatable {
    public var no: String
    public var teacher: String
    public var body: String

    public init(no: String = "", teacher: String = "", body: String = "") {
        self.no = no
        self.teacher = teacher
        self.body = body
    }
}

/// backend/app/schemas.py の SyllabusDetailOut。
/// `extra` / `textbooks` / `references` に日本語キーの辞書が含まれるため、
/// `KadaiJSON.decoder`（snake_case 変換）を通さず明示的 CodingKeys + 標準 JSONDecoder でデコードする。
public struct SyllabusDetail: Codable, Sendable, Equatable {
    public var year: Int
    public var code: String
    public var name: String
    public var nameEn: String
    public var teachers: String
    public var dept: String
    public var grade: String
    public var credits: String
    public var termText: String
    public var slotsText: String
    public var purpose: String
    public var position: String
    public var goals: String
    public var grading: String
    public var notes: String
    public var plan: [SyllabusPlanItem]
    public var textbooks: [[String: String]]
    public var references: [[String: String]]
    public var contact: String
    public var extra: [String: String]
    public var classrooms: [CourseTimetableSlot]

    enum CodingKeys: String, CodingKey {
        case year, code, name, teachers, dept, grade, credits, purpose, position, goals, grading, notes
        case plan, textbooks, references, contact, extra, classrooms
        case nameEn = "name_en"
        case termText = "term_text"
        case slotsText = "slots_text"
    }

    public init(
        year: Int,
        code: String,
        name: String,
        nameEn: String = "",
        teachers: String = "",
        dept: String = "",
        grade: String = "",
        credits: String = "",
        termText: String = "",
        slotsText: String = "",
        purpose: String = "",
        position: String = "",
        goals: String = "",
        grading: String = "",
        notes: String = "",
        plan: [SyllabusPlanItem] = [],
        textbooks: [[String: String]] = [],
        references: [[String: String]] = [],
        contact: String = "",
        extra: [String: String] = [:],
        classrooms: [CourseTimetableSlot] = []
    ) {
        self.year = year
        self.code = code
        self.name = name
        self.nameEn = nameEn
        self.teachers = teachers
        self.dept = dept
        self.grade = grade
        self.credits = credits
        self.termText = termText
        self.slotsText = slotsText
        self.purpose = purpose
        self.position = position
        self.goals = goals
        self.grading = grading
        self.notes = notes
        self.plan = plan
        self.textbooks = textbooks
        self.references = references
        self.contact = contact
        self.extra = extra
        self.classrooms = classrooms
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            year: try c.decode(Int.self, forKey: .year),
            code: try c.decode(String.self, forKey: .code),
            name: try c.decode(String.self, forKey: .name),
            nameEn: try c.decodeIfPresent(String.self, forKey: .nameEn) ?? "",
            teachers: try c.decodeIfPresent(String.self, forKey: .teachers) ?? "",
            dept: try c.decodeIfPresent(String.self, forKey: .dept) ?? "",
            grade: try c.decodeIfPresent(String.self, forKey: .grade) ?? "",
            credits: try c.decodeIfPresent(String.self, forKey: .credits) ?? "",
            termText: try c.decodeIfPresent(String.self, forKey: .termText) ?? "",
            slotsText: try c.decodeIfPresent(String.self, forKey: .slotsText) ?? "",
            purpose: try c.decodeIfPresent(String.self, forKey: .purpose) ?? "",
            position: try c.decodeIfPresent(String.self, forKey: .position) ?? "",
            goals: try c.decodeIfPresent(String.self, forKey: .goals) ?? "",
            grading: try c.decodeIfPresent(String.self, forKey: .grading) ?? "",
            notes: try c.decodeIfPresent(String.self, forKey: .notes) ?? "",
            plan: try c.decodeIfPresent([SyllabusPlanItem].self, forKey: .plan) ?? [],
            textbooks: try c.decodeIfPresent([[String: String]].self, forKey: .textbooks) ?? [],
            references: try c.decodeIfPresent([[String: String]].self, forKey: .references) ?? [],
            contact: try c.decodeIfPresent(String.self, forKey: .contact) ?? "",
            extra: try c.decodeIfPresent([String: String].self, forKey: .extra) ?? [:],
            classrooms: try c.decodeIfPresent([CourseTimetableSlot].self, forKey: .classrooms) ?? []
        )
    }

    /// 端末内 DB の一括バンドル項目からオフライン詳細を組み立てる（圏外用）。
    public init(offline item: SyllabusItem, classrooms: [CourseTimetableSlot] = []) {
        let decoder = JSONDecoder()
        let parsedPlan = (try? decoder.decode([SyllabusPlanItem].self, from: Data(item.planJson.utf8))) ?? []
        let parsedTextbooks: [[String: String]]
        if let rawList = try? JSONSerialization.jsonObject(with: Data(item.textbooksJson.utf8)) as? [[String: Any]] {
            parsedTextbooks = rawList.map { dict in
                dict.mapValues { "\($0)" }
            }
        } else {
            parsedTextbooks = []
        }

        self.init(
            year: item.year,
            code: item.code,
            name: item.name,
            nameEn: item.nameEn,
            teachers: item.teachers,
            dept: item.dept,
            grade: item.grade,
            credits: item.credits,
            termText: item.termText,
            slotsText: item.slotsText,
            purpose: item.purpose,
            position: "",
            goals: item.goals,
            grading: item.grading,
            notes: item.notes,
            plan: parsedPlan,
            textbooks: parsedTextbooks,
            references: [],
            contact: "",
            extra: [:],
            classrooms: classrooms
        )
    }
}

public struct SyllabusSearchFilter: Sendable, Equatable {
    public var quarter: Int?
    public var weekday: String?
    public var period: Int?
    public var grade: String?
    public var dept: String?

    public init(
        quarter: Int? = nil,
        weekday: String? = nil,
        period: Int? = nil,
        grade: String? = nil,
        dept: String? = nil
    ) {
        self.quarter = quarter
        self.weekday = weekday
        self.period = period
        self.grade = grade
        self.dept = dept
    }

    public var isEmpty: Bool {
        quarter == nil
            && (weekday == nil || weekday?.isEmpty == true)
            && period == nil
            && (grade == nil || grade?.isEmpty == true)
            && (dept == nil || dept?.isEmpty == true)
    }
}

public struct SyllabusFilterOptions: Sendable, Equatable {
    public var depts: [String]
    public var grades: [String]
    public var count: Int

    public init(depts: [String], grades: [String], count: Int) {
        self.depts = depts
        self.grades = grades
        self.count = count
    }
}

public struct SyllabusSearchResult: Sendable, Equatable {
    public var total: Int
    public var items: [SyllabusItem]

    public init(total: Int, items: [SyllabusItem]) {
        self.total = total
        self.items = items
    }
}

extension SyllabusItem: Hashable, Identifiable {
    public var id: String { "\(year)-\(code)" }

    public func hash(into hasher: inout Hasher) {
        hasher.combine(year)
        hasher.combine(code)
    }
}
