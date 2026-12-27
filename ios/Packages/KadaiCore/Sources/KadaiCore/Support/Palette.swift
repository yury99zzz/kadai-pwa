import Foundation

/// 締切と危険を示す色の値。アプリ・ウィジェット・共有の拡張で同じ値を使う。
/// 赤は 24 時間以内の締切・休講・危険な操作、黄は 3 日以内の締切・教室変更だけに使う。
public enum Palette {
    public static let dangerLight: UInt32 = 0xC4261C
    public static let dangerDark: UInt32 = 0xFF6B5E
    public static let warningLight: UInt32 = 0x945500
    public static let warningDark: UInt32 = 0xF0B429
}
