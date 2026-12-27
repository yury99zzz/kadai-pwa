import Foundation

/// 大学からのお知らせの「まだ見ていないもの」。端末だけで数える。
public enum NoticeUnread {
    /// 覚えておく番号の上限（新しい番号から残す）
    public static let keepLimit = 500

    /// まだ見ていない番号。`seen` が nil（一度も覚えていない）なら、初回は全部を見たことにする
    public static func unread(ids: [Int], seen: Set<Int>?) -> Set<Int> {
        guard let seen else { return [] }
        return Set(ids).subtracting(seen)
    }

    /// 見た番号を足して、覚えておく分を返す
    public static func merged(seen: Set<Int>?, adding ids: [Int]) -> [Int] {
        Array((seen ?? []).union(ids).sorted().suffix(keepLimit))
    }
}
