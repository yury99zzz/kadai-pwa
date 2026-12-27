import Foundation

/// 指で引き出しを動かす時の高さの計算（教科書の単語・解答）。
public enum DrawerSnap {
    /// 引いている間の高さ。`translation` は下向きが正。段の一番低い所と高い所で止める
    public static func height(base: Double, translation: Double, in levels: [Double]) -> Double {
        guard let low = levels.min(), let high = levels.max() else { return base }
        return Swift.min(Swift.max(base - translation, low), high)
    }

    /// 離した時に落ち着く段。`projected` は、離した時の速さから見込んだ高さ。同じ近さなら低い方
    public static func nearestIndex(to projected: Double, in levels: [Double]) -> Int {
        var best = 0
        for i in levels.indices.dropFirst() where abs(levels[i] - projected) < abs(levels[best] - projected) {
            best = i
        }
        return best
    }
}
