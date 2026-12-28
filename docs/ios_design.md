# 課題リマインダー iOS ネイティブアプリ 詳細実装設計書

最終更新: 2026-12-17  
位置づけ: `docs/spec.md`「iOSアプリ」節の詳細実装正本。**どの AI モデル・開発セッションが担当しても、設計判断に迷わず一貫した品質で実装・テストを完遂できること**を目的とする。

---

## 第0章 設計の前提と絶対守るべき鉄則（Guardrails）

実装に入る前に、すべてのステップで以下のルールを厳守すること。

1. **年額 \$99 の Apple Developer Program に依存しない**
   - 署名は利用者手持ちの **購入署名（GBox から抽出した `.p12` + `.mobileprovision`）** を主軸とし、未署名 `.ipa`（GBox / Feather でのオンデバイス署名や、将来の無料 Apple ID + SideStore 利用）にも同時対応する。
   - 購入署名では署名ベンダーの `.p8`（APNs Auth Key）を取得できないため、**アプリの Bundle ID 宛てに直接 APNs を送信するコードや、`push-to-start` トークン前提の Live Activity コードは絶対に書かない**。
2. **100% Pure Swift 6 + SwiftUI（WebView ラッパー禁止）**
   - ターゲットは **iOS 26.0 以上**（2026-12-27 利用者の判断で 17.0 から引き上げ。iOS 25 以前との互換は考えない。iOS 26.0 より後の API を使う箇所だけ `#available` で分岐）。Swift の言語モードは 5.0 のまま。
   - 画面を `WKWebView` で包んで済ませる実装は一切禁止する。外部ブラウザ表示が許されるのは「Canvas で開く」「Google フォームを開く」等の外部サイト遷移（`SFSafariViewController` または `UIApplication.shared.open`）のみ。
3. **Canvas LMS・大学ポータルへのアクセス規律（現行 `CLAUDE.md` 厳守）**
   - **iOS アプリや Widget から Canvas API を定期ポーリングしてはならない**。課題・コース・時間割・ポータルの定期取得はこれまで通り Oracle Cloud 上の FastAPI スケジューラ（単一ワーカー・最大4並列・優先1枠）だけが行う。
   - **唯一の例外は「小テスト（New Quizzes / Classic Quizzes）のアプリ内受験中の直接通信」**：現行 PWA と同じく、サーバーの `POST /api/assignments/{id}/quiz-launch` で短命トークンを受け取った後、受験中の問題取得・提出は端末の `URLSession` から `https://*.instructure.com` へ直接通信する（Canvas 側から見える IP を本人の IP にするため）。
   - **Canvas のアクセストークン平文は絶対に iOS 端末へ返却・保存しない**。端末が保持するのは本アプリのセッショントークン（`Bearer`）のみとする。
4. **既存 PWA の破壊禁止と後方互換**
   - 既存の Cookie 認証（`session` Cookie）と既存の `/api/*` の入出力型は一切壊さない。友人メンバーや PC ブラウザ、`/seat/` の Web 招待 URL はそのまま動き続ける状態を維持する。
   - DB の変更は必ず **Alembic マイグレーション（`0025` 以降）** で行い、起動時の `alembic upgrade head` と上げ下げ（`upgrade` / `downgrade`）の単体テストを通す。
5. **時刻・プライバシー・テスト規律**
   - 時刻はサーバー DB・ローカル DB・API 通信すべて **UTC（ISO8601 `Z` または `+00:00`）**。画面表示と通知文面でのみ日本時間（`Asia/Tokyo`, UTC+9）に変換する。
   - 通知判定・ローカル通知スケジューリング・期限判定の関数はすべて **`now`（現在時刻）を引数で注入可能** にし、境界時刻（深夜保留・締切変更・停止復帰）の単体テストを必ず書く。
   - 他メンバーの提出状況・本名・学籍番号を一般メンバー向け API / 画面に含めない（`CLAUDE.md` 記載の例外：運用者 `is_admin`、小テスト「みんなの回答」、300人以上宛ての大学お知らせ、カレンダー予定の参加者表示名のみ）。

---

## 第1章 GBox 購入署名の抽出・プロファイル検査・CI ビルド基盤

### 1.1 GBox からの購入署名（`.p12` / `.mobileprovision`）の取り出し手順

iPhone 上の GBox にインポート済みの購入署名は、以下の手順でファイルとして取り出せる。

1. iPhone で **GBox** を開き、「設定（Settings）」→「証明書管理（Certificate Management）」を開く。
2. 現在有効な購入署名をタップし、「証明書をエクスポート（Export Certificate）」を実行する（`.p12` ファイルと `.mobileprovision` ファイル、およびパスワードが出力される。GBox のエクスポート仕様でパスワードが再設定または表示されるため控える）。
3. 「ファイル」アプリまたは AirDrop / iCloud Drive 等で Windows 開発機のローカル作業フォルダ（**必ず `.gitignore` 対象の `.certs/` ディレクトリ**。絶対に Git コミットしない！）に置く：
   - `.certs/cert.p12`
   - `.certs/cert_password.txt`
   - `.certs/profile.mobileprovision`

### 1.2 プロファイル検査スクリプト（`scripts/inspect_provision.py`）の実装仕様

購入署名ベンダーによって `.mobileprovision` に含まれる Entitlements（Wildcard `*` か、明示的 App Group 付きか）が異なる。Windows 上で OpenSSL や Mac がなくても Python（既存の `backend/.venv` の `cryptography` と標準 `plistlib`）だけでプロファイルの中身を完全解析するスクリプト `scripts/inspect_provision.py` を Step I-0 で作成する。

**実装ロジック（`scripts/inspect_provision.py`）**：
- `.mobileprovision` は CMS（PKCS#7 DER）署名構造の中に XML Plist が埋め込まれたバイナリである。
- バイナリ内から `b"<?xml"` の開始位置と `b"</plist>"` の終了位置（`+ 8` バイト）を切り出して `plistlib.loads()` に渡すだけで、全メタデータを正確に辞書化できる（外部コマンド不要）。
- 出力すべき項目（秘密鍵やパスワードは絶対に出力しない）：
  - `TeamName`, `TeamIdentifier`（10桁の英数字、例 `A1B2C3D4E5`）
  - `AppIDName`, `ExpirationDate`, `ProvisionedDevices`（登録 UDID 数）
  - `Entitlements` 内の重要キー：
    - `application-identifier`（例 `A1B2C3D4E5.*` なら Wildcard、`A1B2C3D4E5.com.example.app` なら Explicit）
    - `keychain-access-groups`（通常 `["A1B2C3D4E5.*"]` が入っていることを確認）
    - `com.apple.security.application-groups`（存在するか、どのプレフィックスが許可されているか）
    - `aps-environment`（購入署名でも入っている場合があるが、`.p8` が無いため本設計では使わない）

### 1.3 リポジトリ内の iOS ディレクトリ構成と XcodeGen（`ios/project.yml`）

Mac の Xcode GUI を使わずに Windows 上で全ターゲット・ファイル追加・ビルド設定を 100% テキスト管理するため、`.xcodeproj` は Git にコミットせず **XcodeGen (`ios/project.yml`)** から CI 上で自動生成する。

```text
ios/
├─ project.yml                         # XcodeGen プロジェクト定義
├─ Config/
│  ├─ KadaiApp.entitlements            # Main App 用 Entitlements
│  ├─ KadaiWidgets.entitlements        # Widget + Live Activity 用 Entitlements
│  └─ KadaiShare.entitlements          # Share Extension 用 Entitlements
├─ Packages/
│  └─ KadaiCore/                       # UI非依存の純粋ロジック（Windows / Linux でも swift test 可能）
│     ├─ Package.swift
│     ├─ Sources/KadaiCore/
│     │  ├─ Models/                    # API & ローカル共通 Codable 型
│     │  ├─ Networking/                # KadaiAPIClient, SSEClient, NqNativeClient, ClassicQuizClient
│     │  ├─ Persistence/               # LocalDatabase (GRDB), SyncEngine, OfflineMutationQueue
│     │  ├─ Security/                  # SharedStorage (Dynamic TeamID Keychain + AppGroup)
│     │  ├─ Notifications/             # LocalNotificationAllocator (64枠 & 深夜保留計算)
│     │  ├─ Submission/                # SubmissionNaming (構造力学PDF命名規則)
│     │  └─ Quiz/                      # AnswerIdentityV2, ClassicAutofill, MemberResponses
│     └─ Tests/KadaiCoreTests/         # 時刻注入・境界条件の単体テスト群
├─ KadaiApp/                           # Main iOS App (SwiftUI)
│  ├─ App/                             # KadaiApp.swift, DeepLinkRouter.swift, AppDelegate.swift
│  ├─ Design/                          # Theme.swift, WhenColumn.swift, Components.swift
│  ├─ Features/
│  │  ├─ Auth/                         # RegisterView, DeviceLoginView, BarkSetupSheet
│  │  ├─ Home/                         # HomeView, AssignmentRow, AssignmentDetailView
│  │  ├─ Submission/                   # SubmissionStudioView, DocumentScannerRepresentable
│  │  ├─ Quiz/                         # QuizTakeView, QuestionViews/*, SharedAnswersPanel
│  │  ├─ Calendar/                     # CalendarRootView, WeekTimetableGrid, MonthCalendarView, EventFormSheet
│  │  ├─ Materials/                    # MaterialsRootView, NativePdfViewer, TextbookCompanionSheet, SyllabusSearchView
│  │  ├─ Menu/                         # MenuView, NoticesView, SettingsView, PatchNotesView, SeatGameView
│  │  └─ Admin/                        # AdminConsoleView (Face ID Guarded)
│  └─ Resources/                       # Assets.xcassets, Localizable.xcstrings, Info.plist
├─ KadaiWidgets/                       # WidgetKit Extension (Widgets + Live Activities)
│  ├─ KadaiWidgetBundle.swift
│  ├─ UpcomingAssignmentsWidget.swift  # Interactive Widget (AppIntent 提出済みボタン付き)
│  ├─ NextClassWidget.swift            # 今日の授業・次の教室・休講/教室変更反映
│  ├─ LockScreenWidgets.swift          # ロック画面用 Accessory Widgets
│  └─ DeadlineLiveActivity.swift       # Dynamic Island & ロック画面カウントダウン
└─ KadaiShareExtension/                # Share Extension (写真/ファイルから直接 Canvas 提出)
   ├─ ShareViewController.swift
   └─ ShareSubmissionView.swift
```

**`ios/project.yml` の必須設定仕様**：
- `options.bundleIdPrefix`: 既定値 `jp.ac.nu.cit.kadai`（CI 署名時にプロファイルが Explicit Bundle ID を要求する場合は環境変数 `APP_BUNDLE_ID` で上書き可能にする）。
- 3ターゲットの Bundle ID 階層（iOS の仕様上、Extension の Bundle ID は必ず Main App の Bundle ID に `.xxx` を付けた子階層でなければならない）：
  - `KadaiApp`: `${APP_BUNDLE_ID}`（既定 `jp.ac.nu.cit.kadai.app`）
  - `KadaiWidgets`: `${APP_BUNDLE_ID}.widgets`
  - `KadaiShareExtension`: `${APP_BUNDLE_ID}.share`
- `KadaiApp` の `Info.plist` に必ず入れるキー：
  - `CFBundleURLTypes`: URL Scheme `kadai`（ディープリンク `kadai://...` 受信用）
  - `LSApplicationQueriesSchemes`: `["bark"]`（Bark アプリのインストール判定とワンタップペアリング用）
  - `NSSupportsLiveActivities`: `true`（Live Activity ローカル開始に必須。Entitlement ではなく Info.plist キーなので購入署名・無料署名すべてで動作する）
  - `NSCameraUsageDescription`: `"手書きの課題答案をスキャンして提出用PDFを作成するためにカメラを使用します。写真は端末内でのみ処理されます。"`
  - `NSFaceIDUsageDescription`: `"管理画面およびアプリのロック解除に Face ID を使用します。"`
  - `UIBackgroundModes`: `["fetch"]`
  - `BGTaskSchedulerPermittedIdentifiers`: `["jp.ac.nu.cit.kadai.refresh"]`（署名で Bundle ID が変わっても変えない固定の値。1時間より後に同期して端末の通知を組み直す。実行時刻は iOS が決める。2026-12-27）
- 外部 Swift Package 依存は最小・高信頼の1つのみとする：
  - **`GRDB.swift`**（`https://github.com/groue/GRDB.swift`, `from: "7.0.0"`）：端末内 SQLite + FTS5 全文検索 + SwiftUI リアクティブ監視用。それ以外（通信・暗号・圧縮・PDF・スキャナ・Haptics）はすべて Apple 標準フレームワークのみで実装し、依存破損リスクをゼロにする。

### 1.4 GitHub Actions ビルド＆自動署名パイプライン（`.github/workflows/ios-build.yml`）

- 実行環境：`runs-on: macos-26`（Apple Silicon ARM64、Xcode 26.x）。古い Xcode（iOS 18 の SDK）で作ると、iOS 26 の端末でも旧来の見た目で動き、ガラス調のタブにならない。
- トリガー：`ios/**` の変更 push（または手動 `workflow_dispatch` と `v*` タグ）。無駄な Actions 分数消費を防ぐため、`backend/**` や `frontend/**` のみの変更では起動しない。
- キャッシュ：`~/Library/Caches/org.swift.swiftpm` と DerivedData の SourcePackages を `Package.resolved` ハッシュでキャッシュし、ビルド時間を 2〜3 分に抑える。
- **2段階成果物出力**：
  1. **未署名 IPA の生成（常時実行）**：
     - `xcodebuild build -project ios/Kadai.xcodeproj -scheme KadaiApp -configuration Release -destination 'generic/platform=iOS' CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY=""`
     - 生成された `KadaiApp.app` を `Payload/KadaiApp.app` に配置し、`zip -qry Kadai-Unsigned.ipa Payload` で **`Kadai-Unsigned.ipa`** を出力する（GBox や Feather にそのまま読み込ませてオンデバイス署名可能）。
  2. **CI 購入署名済み IPA の生成（GitHub Secrets に `IOS_P12_BASE64`, `IOS_P12_PASSWORD`, `IOS_PROVISION_BASE64` が登録されている場合に自動実行）**：
     - 一時キーチェーンを作成して `.p12` をインポート。
     - `.mobileprovision` から `TeamIdentifier` と許可済み Entitlements（`keychain-access-groups` および `com.apple.security.application-groups` の有無）を Python ワンライナーで読み取り、プロファイルが許可していない Entitlement キーを自動除去した上で、**内側から外側へ順番に（① Frameworks / dylib → ② `KadaiWidgets.appex` / `KadaiShareExtension.appex` → ③ `KadaiApp.app` 本体）** `codesign --force --sign` で署名し、**`Kadai-Signed.ipa`** を出力する。
     - 公開リポジトリの成果物は誰でも取れるので、署名済み IPA は手元の鍵で暗号化して置く（`Kadai-Signed-IPA-Encrypted`）。`sh scripts/fetch_ipa.sh` で取り出す（2026-12-22）。
     - 注意：Wildcard プロファイル（`*`）の `.mobileprovision` は1枚で Main App と両 Extension のすべてに埋め込み（`embedded.mobileprovision` コピー）可能である。Explicit プロファイルの場合は拡張用のプロファイルが無ければ `--strip-extensions` オプションも選択できるようにする。

### 1.5 GBox ソフトウェアソース（`repo.json`）および OTA 自己更新仕様

自分の iPhone 上の GBox に1回だけソース URL を登録しておけば、以後新しいビルドが出るたびに GBox 上で「更新」をタップするだけでオンデバイス署名＆上書きアップデートが完了する。

FastAPI に `GET /api/ios/gbox-repo.json?key=<repo_token>`（`.env` の `IOS_REPO_TOKEN` で保護し、第三者には非公開）を用意し、以下の JSON を返す：

```json
{
  "name": "課題リマインダー Private Repo",
  "identifier": "jp.ac.nu.cit.kadai.repo",
  "apps": [
    {
      "name": "課題リマインダー",
      "bundleIdentifier": "jp.ac.nu.cit.kadai.app",
      "version": "1.0.0",
      "versionDate": "2026-12-17T12:00:00+09:00",
      "versionDescription": "最新の更新内容（patch_notes.json の先頭から自動生成）",
      "downloadURL": "https://<DOMAIN>/api/ios/releases/Kadai.ipa?key=<repo_token>",
      "iconURL": "https://<DOMAIN>/pwa-512x512.png",
      "localizedDescription": "日大生産工学部 Canvas・時間割・ポータル統合アプリ"
    }
  ]
}
```

---

## 第2章 Dynamic Team ID Keychain ＆ App Group 共有ストレージ実装仕様

Main App・WidgetKit Extension・Share Extension の3プロセス間で認証トークンとスナップショットを確実に共有するため、`KadaiCore/Sources/KadaiCore/Security/SharedStorage.swift` を以下の仕様で実装する。

### 2.1 なぜ動的 Team ID 解決が必要か

GBox でオンデバイス署名したり、購入署名を翌年別ベンダーに更新したりすると、バイナリ署名時の `AppIdentifierPrefix`（10桁の Team ID、例 `8X9Y2Z3A4B.`）や `CFBundleIdentifier` が変化する。ハードコードされた App Group 名は Wildcard プロファイルで拒否されるが、**同一 `.p12` で署名されたターゲット間の Keychain Access Group (`<TeamID>.kadai.shared`) は Wildcard プロファイル（`keychain-access-groups: ["<TeamID>.*"]`）で 100% 許可される**。

### 2.2 `SharedStorage.swift` の正確な実装コード骨格

Entitlements ファイル（3ターゲット共通）には以下を記載する：
```xml
<key>keychain-access-groups</key>
<array>
    <string>$(AppIdentifierPrefix)kadai.shared</string>
</array>
```
（※GBox のオンデバイス署名ツールは `$(AppIdentifierPrefix)` または先頭の旧 Team ID を購入署名の Team ID に自動置換する。さらに実行時コードでも以下の動的解決を行うことで絶対的な安全性を確保する。）

```swift
import Foundation
import Security
import Compression

public final class SharedStorage: Sendable {
    public static let shared = SharedStorage()

    private let service = "jp.ac.nu.cit.kadai.shared"
    private let resolvedAccessGroup: String?
    private let appGroupURL: URL?

    private init() {
        self.resolvedAccessGroup = Self.detectTeamPrefix().map { "\($0)kadai.shared" }
        // App Group がプロファイルで有効な場合のみ URL が返り、かつ書き込みテストが通るか確認する
        let mainBundle = Self.mainAppBundleIdentifier()
        let candidateGroup = "group.\(mainBundle)"
        if let url = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: candidateGroup),
           Self.verifyWritable(url: url) {
            self.appGroupURL = url
        } else {
            self.appGroupURL = nil
        }
    }

    /// ダミーの Keychain 項目の属性から "<10桁TeamID>." を動的に取得する
    private static func detectTeamPrefix() -> String? {
        let probeAccount = "__team_id_probe__"
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "jp.ac.nu.cit.kadai.probe",
            kSecAttrAccount as String: probeAccount,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlock,
            kSecReturnAttributes as String: true
        ]
        var result: CFTypeRef?
        var status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound {
            var addQuery = query
            addQuery[kSecValueData as String] = Data([0x01])
            status = SecItemAdd(addQuery as CFDictionary, &result)
        }
        guard status == errSecSuccess,
              let attrs = result as? [String: Any],
              let group = attrs[kSecAttrAccessGroup as String] as? String,
              let dotIndex = group.firstIndex(of: ".") else {
            return nil
        }
        return String(group[...dotIndex]) // 例: "A1B2C3D4E5."
    }

    /// Extension から呼ばれた場合でも親アプリの Bundle ID を返す
    public static func mainAppBundleIdentifier() -> String {
        let id = Bundle.main.bundleIdentifier ?? "jp.ac.nu.cit.kadai.app"
        if Bundle.main.bundleURL.pathExtension == "appex",
           let lastDot = id.lastIndex(of: ".") {
            return String(id[..<lastDot])
        }
        return id
    }

    private static func verifyWritable(url: URL) -> Bool {
        let probe = url.appendingPathComponent(".probe")
        do {
            try Data([0x01]).write(to: probe, options: .atomic)
            try? FileManager.default.removeItem(at: probe)
            return true
        } catch {
            return false
        }
    }

    // Keychain 読み書き（kSecAttrAccessibleAfterFirstUnlock 必須：ロック中の Widget / BGTask から読むため！）
    public func setData(_ data: Data, forKey key: String) throws {
        var baseQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: key
        ]
        if let group = resolvedAccessGroup {
            baseQuery[kSecAttrAccessGroup as String] = group
        }
        SecItemDelete(baseQuery as CFDictionary)
        var addQuery = baseQuery
        addQuery[kSecValueData as String] = data
        addQuery[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        let status = SecItemAdd(addQuery as CFDictionary, nil)
        // 万一カスタムグループ指定が -34018 (errSecMissingEntitlement) になった場合はデフォルトグループへフォールバック
        if status == -34018 && resolvedAccessGroup != nil {
            baseQuery.removeValue(forKey: kSecAttrAccessGroup as String)
            SecItemDelete(baseQuery as CFDictionary)
            var fallback = baseQuery
            fallback[kSecValueData as String] = data
            fallback[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
            SecItemAdd(fallback as CFDictionary, nil)
        }
    }

    public func getData(forKey key: String) -> Data? {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: key,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne
        ]
        if let group = resolvedAccessGroup {
            query[kSecAttrAccessGroup as String] = group
        }
        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)
        if status == errSecSuccess { return item as? Data }
        if status == -34018 && resolvedAccessGroup != nil {
            query.removeValue(forKey: kSecAttrAccessGroup as String)
            if SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess {
                return item as? Data
            }
        }
        return nil
    }
}
```

**必須の保存キー定義**：
- `"session_token"`：FastAPI の Bearer セッショントークン（32バイト urlsafe 文字列）。**これが存在する限り、通信エラー時に絶対に登録画面へ戻してはならない**。
- `"server_base_url"`：`https://<DOMAIN>`（初期設定またはビルド設定から投入）。
- `"student_number_v2"`：学生番号の下5桁（例 `"31203"`。サーバー非送信）。
- `"widget_snapshot_zlib"`：`WidgetSummaryResponse` の JSON を Zlib 圧縮した `Data`（Widget がオフライン時でも即座に表示するためのキャッシュ）。
- `"bark_local_config"`：Bark ペアリング済みのデバイスキーとローカル確認用メタデータ。

### 2.3 証明書張り替え・失効（Revoke）対策：「端末限定データの3秒復元バックアップ」

将来、購入署名が期限切れや Revoke で別チームの証明書に変わった場合、再インストール時にローカル Keychain の Team ID が変わるため端末限定の設定がリセットされる（課題・提出記録・コース選択・Canvas 連携はすべてサーバー DB にあるため消えない）。
これに備え、設定画面に **「端末設定の引き継ぎ文字列をコピー」** 機能を設ける：
- 学生番号下5桁・通知モード設定・お気に入りオフライン資料 ID リストだけの小さな JSON を Base64 化した文字列（またはアプリ内からサーバーの `users` ではなく端末追加ワンタイムコード発行時に任意で引き継げる一時メモ）として出力・1タップ復元できるようにする（学生番号自体はサーバー DB に永続保存しないルールを守るため、ユーザーがクリップボード/メモ帳に貼れる短い JSON コード `KADAI-PREF:...` にする）。

---

## 第3章 バックエンド拡張・`bark-server` 同居・3層ハイブリッド通知仕様

### 3.1 Docker Compose と Caddyfile のゼロトラスト構成

`bark-server` は公式イメージ `finab/bark-server` に Bark アプリ（`me.fin.bark`）向けの正規 APNs 証明書が内蔵されているため、Apple Developer アカウント無しでそのまま Production APNs へ送信できる。

**`docker-compose.yml` への追加仕様**：
```yaml
  bark:
    image: finab/bark-server:v2.4.1  # 版を固定（2026-12-22）
    restart: unless-stopped
    volumes:
      - bark_data:/data
    # ホスト側ポートは一切公開しない（Docker 内部ネットワークからのみ到達可能）
    expose:
      - "8080"
    logging:
      driver: json-file
      options:
        max-size: "5m"
        max-file: "2"
```
（末尾の `volumes:` に `bark_data:` を追加する。）

**`Caddyfile` への追加仕様（踏み台防止の厳格ルーティング）**：
iPhone の Bark アプリがカスタムサーバー登録時に叩くのは `/ping` と `/register`（GET/POST）のみである。`/push` や `/<device_key>/*` を外部インターネットに公開すると第三者に悪用される恐れがあるため、**外部からは `/bark/ping` と `/bark/register*` だけを許可し、プッシュ送信は `backend` コンテナから `http://bark:8080/push` へ内部通信でのみ行う**：

```caddyfile
	# Bark デバイス登録・疎通確認のみ外部公開（プッシュ送信 /push は外部から遮断し backend 内部通信のみ許可）
	handle_path /bark/* {
		@allowed path /ping /register /register/*
		handle @allowed {
			reverse_proxy bark:8080
		}
		handle {
			respond "Forbidden" 403
		}
	}
```

### 3.2 Alembic マイグレーション `0025_ios_devices.py` と `IosDevice` モデル

現在の最新マイグレーションは `0024_exam_hints.py`（`revision = "0024"`）であるため、次は **`backend/alembic/versions/0025_ios_devices.py`**（`revision = "0025"`, `down_revision = "0024"`）を作成する。

**`ios_devices` テーブル定義（`backend/app/models.py` に `IosDevice` を追加）**：

| 列名 | 型 | 制約 / 既定値 | 説明 |
| --- | --- | --- | --- |
| `id` | `Integer` | PK | デバイス行 ID |
| `user_id` | `Integer` | FK(`users.id`, `ondelete="CASCADE"`), index, not null | 所有ユーザー |
| `session_id` | `Integer \| None` | FK(`sessions.id`, `ondelete="SET NULL"`), unique | 紐づくセッション（ログアウトで連動把握） |
| `device_name` | `String(64)` | not null, default `"iPhone"` | 設定・管理画面表示用 |
| `notif_mode` | `String(16)` | not null, default `"bark_all"` | `"bark_all"` / `"hybrid"` / `"local_only"` |
| `bark_enabled` | `Boolean` | not null, default `False` | Bark APNs 送信が有効か |
| `bark_device_key_enc` | `Text \| None` | nullable | `bark-server` が発行した device_key（`token_crypto.encrypt_token` で暗号化） |
| `bark_cipher_key_enc` | `Text \| None` | nullable | 32文字 ASCII の AES-256 鍵（`token_crypto.encrypt_token` で暗号化。ログ・API 応答に絶対出さない） |
| `mute_web_push` | `Boolean` | not null, default `True` | このデバイスが有効な間、同一ユーザーの Web Push 送信を抑止して二重着信を防ぐ |
| `local_horizon_at` | `UtcDateTime \| None` | nullable | `notif_mode="hybrid"` 時に端末がローカル通知を予約済みである上限 UTC 時刻 |
| `local_state_hash` | `String(64) \| None` | nullable | ローカル予約時点の未提出課題集合の SHA-256 先頭16文字（別端末で提出状況が変わったらサーバー通知を再開する判定用） |
| `app_version` | `String(32) \| None` | nullable | iOS アプリのバージョン文字列 |
| `created_at` | `UtcDateTime` | not null, default `utcnow` | 作成日時 |
| `last_seen_at` | `UtcDateTime \| None` | nullable | 最終同期日時 |
| `last_push_at` | `UtcDateTime \| None` | nullable | 最終 Bark 送信成功日時 |

`CheckConstraint("notif_mode IN ('bark_all', 'hybrid', 'local_only')", name="ios_notif_mode")` を付与する。

### 3.3 Bearer 認証拡張（`backend/app/api/deps.py` と iOS 用認証エンドポイント）

1. **`deps.py` の `get_current_user` 修正**：
   - まず `auth_header = request.headers.get("Authorization")` を確認し、`"Bearer "`（大文字小文字不問）で始まる場合はその後ろのトークン文字列を取り出す。
   - 無ければ従来通り `request.cookies.get(SESSION_COOKIE)` を取り出す。
   - 以降の `UserSession.token_hash == hash_token(token)` 照合、`LAST_SEEN_WRITE_INTERVAL`（10分間隔での書き込み錠競合回避）は既存コードと **100% 共通** にする。
2. **iOS 用セッション発行 API（`backend/app/api/ios.py` に新設）**：
   - 既存の `POST /api/register` と `POST /api/device-login` は Web 向けに `HttpOnly` Cookie だけを発行し JSON 本文にはトークンを含めない。既存スキーマ `MeOut` を変えないため、内部の登録・ワンタイムコード検証処理を共通関数に切り出した上で、以下の2エンドポイントを `/api/ios` 配下に用意する：
     - `POST /api/ios/register`：入力 `token` と `display_name`（登録と Canvas 連携を同時に行う） → 出力 `IosAuthOut(session_token: str, me: MeOut)`
     - `POST /api/ios/device-login`：入力 `DeviceLoginIn` → 出力 `IosAuthOut(session_token: str, me: MeOut)`
   - どちらも既存の `register_limiter`（同一 IP から1分10回まで）を必ず通す。`session_token` はログに絶対出力しない。

### 3.4 Bark E2EE 暗号化送信モジュール（`backend/app/bark_push.py`）の完全仕様

追加の pip パッケージは入れず、既存の `cryptography==50.0.1` と `httpx==0.28.1` で実装する。

**Bark の E2EE 復号仕様（Bark 公式 iOS Notification Service Extension の厳密な仕様）**：
- アルゴリズム：**AES-256-CBC**、パディング：**PKCS#7（ブロック長 128bit = 16byte）**。
- 鍵（Key）：**32文字の印字可能英数字 ASCII（UTF-8 でちょうど 32 バイト）**。
- IV（初期化ベクトル）：プッシュごとに毎回ランダム生成する **16文字の印字可能英数字 ASCII（UTF-8 でちょうど 16 バイト）**。（※Bark の `/push` API は JSON 文字列 `"iv"` を UTF-8 バイト列としてそのまま AES の IV に使うため、生のバイナリではなく英数字 16 文字を使うことで文字コード変換事故が 100% 起きない。）
- 暗号化対象：通知パラメータ辞書を `json.dumps(inner_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")` したバイト列。
- 送信 JSON（`POST http://bark:8080/push`、環境変数 `BARK_INTERNAL_URL` 初期値 `"http://bark:8080"`）：
  ```json
  {
    "device_key": "<復号した bark_device_key>",
    "ciphertext": "<AES-256-CBC 暗号文の標準 Base64 文字列>",
    "iv": "<16文字のランダム英数字>",
    "level": "timeSensitive"
  }
  ```
  （※`level` のみ APNs ヘッダの `interruption-level` 設定に必要なため外側にも付与し、内側 JSON にも同じ値を入れる。タイトル・本文・URL は外側には一切含めないため、APNs 上では完全な暗号文になる。）

**Python 暗号化コード（`backend/app/bark_push.py` にそのまま実装する関数）**：
```python
import base64
import json
import secrets
import string
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

_ALNUM = string.ascii_letters + string.digits

def generate_bark_cipher_key() -> str:
    """32バイト（32文字ASCII）の AES-256 共通鍵を生成する。"""
    return "".join(secrets.choice(_ALNUM) for _ in range(32))

def encrypt_bark_payload(inner: dict[str, object], key_32: str, iv_16: str | None = None) -> tuple[str, str]:
    """Bark E2EE (AES-256-CBC + PKCS7) で暗号化し、(ciphertext_b64, iv_str) を返す。"""
    key_bytes = key_32.encode("ascii")
    if len(key_bytes) != 32:
        raise ValueError("Bark cipher key must be 32 ASCII chars")
    iv_str = iv_16 or "".join(secrets.choice(_ALNUM) for _ in range(16))
    iv_bytes = iv_str.encode("ascii")
    if len(iv_bytes) != 16:
        raise ValueError("Bark IV must be 16 ASCII chars")

    plaintext = json.dumps(inner, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plaintext) + padder.finalize()
    cipher = Cipher(algorithms.AES(key_bytes), modes.CBC(iv_bytes))
    encryptor = cipher.encryptor()
    ct = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(ct).decode("ascii"), iv_str
```

**Web URL → iOS カスタム URL スキーム変換規則（`web_url_to_kadai_url(url: str) -> str`）**：
既存の通知ジョブが渡す `url` 引数をそのまま受け取り、iOS 向けに以下の規則で変換する：
- `"/"` → `"kadai://home"`
- `"/a/{assignment_id}"` → `"kadai://assignment/{assignment_id}"`（URL エンコード維持）
- `"/a/{assignment_id}/take?shared=1"` → `"kadai://quiz/{assignment_id}?shared=1"`
- `"/a/{assignment_id}/take"` → `"kadai://quiz/{assignment_id}"`
- `"/calendar"` または `"/calendar?..."` → `"kadai://calendar"`（クエリ `?d=YYYY-MM-DD` 等があればそのまま引き継ぐ）
- `"/timetable"` → `"kadai://timetable"`
- `"/materials"` → `"kadai://materials"`
- `"/notices"` → `"kadai://notices"`
- `"/patch-notes"` または `"/patch-notes#{patch_id}"` → `"kadai://patch-notes?id={patch_id}"`
- `"/settings"` → `"kadai://settings"`
- `"/admin"` → `"kadai://admin"`

**通知 `tag` → Bark `group` & `level` マッピング**：
- `TAG_REMINDER` (`"kadai"`): `group="kadai-reminder"`, `level="timeSensitive"`
- `TAG_SCHEDULED` (`"kadai-scheduled"`): `group="kadai-scheduled"`, `level="timeSensitive"`
- `TAG_TIMETABLE` (`"kadai-timetable"`): `group="kadai-timetable"`, `level="timeSensitive"`
- `TAG_ADMIN` (`"kadai-admin"`): `group="kadai-admin"`, `level="timeSensitive"`
- `TAG_FEEDBACK` (`"kadai-feedback"`): `group="kadai-feedback"`, `level="active"`
- `TAG_LINK` (`"kadai-link"`): `group="kadai-link"`, `level="active"`
- `TAG_CALENDAR` (`"kadai-calendar"`): `group="kadai-calendar"`, `level="active"`
- `TAG_TEST` (`"kadai-test"`): `group="kadai-test"`, `level="active"`

### 3.5 既存通知コード（`push.py`, `notify.py`, `me.py`, `admin.py`）の必須変更箇所

見落とすと「Web Push を登録していない iOS ユーザーに通知が飛ばない」不具合になるため、以下の4箇所を漏れなく更新する：

1. **`backend/app/push.py` の `send_to_user`**：
   - `user_id` に紐づく有効な `IosDevice`（`bark_enabled == True` かつ `bark_device_key_enc != None` かつ `bark_cipher_key_enc != None`）を取得する。
   - もし有効な `IosDevice` のうち1台でも `mute_web_push == True` であれば、`PushSubscription`（Web Push）への送信ループをスキップする（同一 iPhone での二重通知防止）。
   - 各有効 `IosDevice` に対し `bark_push.send_bark_one(db, device, title=title, body=body, url=web_url_to_kadai_url(url), tag=tag)` を呼ぶ。`bark-server` が 400（無効な device_key / APNs `BadDeviceToken` / `Unregistered`）を返した場合は `device.bark_enabled = False` にして無効化する。一時的なタイムアウト・5xx は無効化せず `False` を返す（次の毎分判定で再送される）。
   - `sent` カウントには Web Push 成功数 ＋ Bark 成功数の合計を返す。
2. **`backend/app/jobs/notify.py` の `notify_once`（575行付近）と `has_push_targets`（740行付近）**：
   - `with_targets` を `PushSubscription.user_id` **または** 有効な `IosDevice.user_id` の和集合（`union`）に変更する。
   - `has_push_targets(db)` も `PushSubscription` または有効な `IosDevice` が 1 件以上あれば `True` を返す。
   - **`notif_mode` の調停ルール**：
     - 既定値 `"bark_all"`（推奨）：サーバーがすべての通知（締切 24h/3h/1h・新着・採点・休講・全問正解など）を Bark E2EE で即時配信する。iOS アプリ側のローカル通知は「サーバーと 2 時間以上同期できていない圏外時のバックアップ通知（同期するたびに未来側へスライド）」および「ユーザーが個別にセットしたカスタムリマインド」に徹するため、**PC で提出した後に iPhone のローカル通知が誤爆することが絶対に起きない**。
     - `"hybrid"`：締切段階（`24h`, `3h`, `1h`）のうち、端末の `local_horizon_at` 以内かつ `local_state_hash` が現在の未提出課題集合と一致している間だけサーバー送信を抑制し、端末のインタラクティブ・ローカル通知に任せる。状態が変わった（PC で提出した、新着課題が増えた、締切が変わった）瞬間に `local_state_hash` が不一致になるため、自動的にサーバーからの通知が再開される安全設計とする。
     - `"local_only"`：端末が予約できていれば（`local_horizon_at` が今より先で `local_state_hash` がある）、締切段階はサーバーから送らない。端末の最後の報告（`last_seen_at`）より後に見つかった課題は端末が知らないので送る。新着・採点などはサーバーから届く（2026-12-27）。
3. **`backend/app/api/me.py` と `backend/app/api/admin.py`**：
   - `push_count` の集計に有効な `IosDevice` の件数を加算する（管理画面の「通知オフ」警告が iOS 専用ユーザーに誤表示されないようにし、`last_push_at` も `last_success_at` と比較して最新方を表示する）。

### 3.5b APNs（ネイティブアプリへの直接の通知、2026-12-27 追加）

自分の Apple Developer 登録と Ad Hoc 署名にしたので、アプリの Bundle ID へ直接 APNs を送る（0章の「書かない」は購入署名が前提の古い決まり）。運用者は Bark を使わない。

- 端末：通知を許可していれば `registerForRemoteNotifications` し、端末トークンを `PUT /api/ios/devices/me` の `apns_token` で送る（許可していなければ空文字で消す）。署名の entitlements に `aps-environment`（プロファイルに入っている時だけ）
- サーバー：`backend/app/apns_push.py`。`.env` の `APNS_KEY_P8_BASE64`・`APNS_KEY_ID`・`APNS_TEAM_ID` が揃っている時だけ送る。APNs の通知先がある端末は Bark より優先。410・`BadDeviceToken` で通知先を消す。ログアウトした端末には送らない。同じトークンは最後に登録した行だけが持つ
- 本文に `url`（kadai://）、課題1件なら `assignment_id` と長押し操作のカテゴリ
- `apns_active` の端末は、「Canvasでは未提出」と「公開されました」の端末通知を予約しない（サーバーから届くため）
- `TAG_REMINDER` の `interruption-level` は、急ぐもの（締切まで1時間以内・「Canvasでは未提出」）だけ `time-sensitive`、ほかは `active`（Bark の表は変えない）
- 通知の設定画面は開くたびに `GET /api/ios/devices/me` でサーバーから届く状態を確かめて表示し、テスト通知は `sent` が 0 なら失敗と出す

### 3.6 Bark ワンタップ・ペアリング UX（手入力ゼロの連携フロー）

iOS アプリの設定画面（および初回オンボーディング）でユーザーがやる操作を極限まで簡単にする：
1. アプリが `UIApplication.shared.canOpenURL(URL(string: "bark://")!)` で Bark のインストール有無を確認。無ければアプリ内で App Store の Bark ページを開くボタンを表示。
2. 「① Bark に通知サーバーを登録」ボタンを押すと、`UIApplication.shared.open(URL(string: "bark://")!)`（またはサーバー URL `https://<DOMAIN>/bark` をクリップボードにコピーして Bark を起動）し、Bark 上で自動発行された URL（`https://<DOMAIN>/bark/<device_key>/`）をコピーして課題アプリに戻る。
3. 課題アプリに戻った瞬間（または「貼り付けてペアリング」タップ時）、課題アプリが：
   - 端末内で 32文字の `cipher_key` を自動生成し、
   - `POST /api/ios/devices/pair` に `{ device_name, bark_device_key, bark_cipher_key, notif_mode, mute_web_push }` を HTTPS で送信（サーバーは `CANVAS_TOKEN_KEY` の Fernet で暗号化保存）、
   - 同時に Bark の URL スキーム（または Bark の暗号化設定画面用の自動コピー案内：Algorithm=`AES256`, Mode=`CBC`, Padding=`pkcs7`, Key=`<32文字>`）を設定し、直後に `POST /api/ios/devices/test-push` を叩いて **暗号化テスト通知が1秒で届き、タップで `kadai://settings?paired=1` に戻ってくる** ところまでを一気通貫で確認させる。

### 3.7 オンデバイス 64枠ローカル通知アロケータ（`LocalNotificationAllocator.swift`）

通知設定の「次に届く通知」は、端末の未提出・非ミュート課題から深夜保留と重複を反映し、時刻順に最大3件を表示する。

`KadaiCore/Sources/KadaiCore/Notifications/LocalNotificationAllocator.swift` に純粋関数（`now: Date` 引数注入）として実装する。

- **入力**：未提出・非ミュートの `LocalAssignment` 配列、カレンダー予定 `LocalCalendarEvent` 配列、ユーザー設定（`notify24h`, `notify3h`, `notify1h`, `quietStart`, `quietEnd`）、デバイスの `notifMode`、最終同期時刻 `lastSyncedAt`。
- **計算ルール**：
  1. `notifMode == .hybrid` または `.localOnly` の場合：各未提出課題の `dueAt` から `-24h`, `-3h`, `-1h` の発火時刻、および未来の `unlockAt` を列挙する。
  2. `notifMode == .barkAll` の場合：オンライン時はサーバーが即時通知するため二重に鳴らさないよう、**これから来る段階だけ**を「圏外で同期が途絶えた場合の控え」として予約し、2時間以内の段階は `now + 2時間` へ繰り下げる（締切を超えるなら作らない）。過ぎた段階はサーバーが送った後なので作り直さない。繰り下げた通知の題名は「締切が近い」にする（2026-12-27）。
  - 本文には「科目名・M/D HH:mm まで」と絶対の締切を書く。`interruptionLevel` は締切まで1時間以内と「Canvasでは未提出」だけ `.timeSensitive`。`unlockAt` の通知は「新しい課題」の設定がオンで `apns_active` でない時だけ予約する。
  - 組み直しは 1 つずつ順に行う。提出済み・ミュートになった課題の手動スヌーズ（`snooze-`）は消す。スヌーズは締切を越えないように手前へ寄せる。
  - 同期は、認証切れ・ログアウトをはさんだ結果を書き戻さない。サーバーの失敗（5xx）の操作はその課題だけ後回しにし、断られた操作（4xx）は画面に知らせる。
  3. **深夜保留（Quiet Hours）計算**：`backend/app/jobs/notify.py` の `in_quiet_hours` / `quiet_end_at` / `must_send_during_quiet` と **1分単位まで同一のロジック** を適用する。深夜帯に入る通知は、その深夜帯終了時刻（例：翌朝 07:00 JST）より前に `dueAt` が来る場合を除き、すべて翌朝 07:00 JST の1つのまとめローカル通知（`"締切が近い課題が N 件あります"`、本文は課題名と締切を3件まで。タップで一覧）に合流させる。1件だけならその課題の通知を朝に移し、題名は「締切が近い」にする。
  - **出したつもり（2026-12-27 追加）**：提出済みの印があるのに Canvas では未提出（`mismatch`）の課題は、締切の 3 時間前の通知を端末にも予約する（深夜保留は同じ規則）。提出済みにした直後に同期して、この判定を取り込む。
  4. 未来の発火時刻が近い順にソートし、**上位 60 件**（iOS 上限 64 件のうち 4 枠はユーザー手動スヌーズ用に確保）だけを `UNNotificationRequest` に変換して差分更新する。
- **インタラクティブ通知カテゴリ（`UNNotificationCategory`）**：
  - カテゴリ ID `"ASSIGNMENT_REMINDER"`（単一課題通知時、`userInfo: ["assignment_id": id]`）：
    - Action 1: `"MARK_DONE"`（タイトル `"提出済みにする"`、`options: []`＝アプリを画面表示せずバックグラウンドでローカル DB 更新＋`PUT /api/assignments/{id}/done` 送信＋Widget リロード！）
    - Action 2: `"SNOOZE_30M"`（タイトル `"30分後に再通知"`、`options: []`＝`now + 30m` に単発ローカル通知を追加）
    - Action 3: `"MUTE_ASSIGNMENT"`（タイトル `"ミュート"`、`options: [.destructive, .authenticationRequired]`＝ローカル DB 更新＋`PUT /api/assignments/{id}/mute`）
  - どの操作も画面の操作と同じ道（端末 DB → 送信 → 通知の組み直し → ウィジェット・ロック画面の更新）を通してから完了を返す。`.providesAppNotificationSettings` を付け、iPhone の設定からアプリの通知の画面を開けるようにする（2026-12-27）

---

## 第4章 モバイル高速差分同期 API と端末内 `GRDB.swift` Local-First DB 設計

### 4.1 統合同期 API（`GET /api/ios/sync`）と Widget 専用 API（`GET /api/ios/widget-summary`）

どちらも **`backend/app/api/ios.py`** に実装し、**SQLite のみを参照する（Canvas / Google / ポータルへの外部 HTTP 通信は一切行わない）**。

#### `GET /api/ios/sync?since=<ISO8601_UTC_or_empty>&calendar_start=<YYYY-MM-DD>&calendar_end=<YYYY-MM-DD>`
1回の通信でアプリのメイン4タブに必要な最新データをすべて返す。
- `server_now`: `datetime`（UTC）
- `me`: 既存の `MeOut` と同一構造 ＋ `canvas_linked: bool`, `canvas_status: str | None`
- `courses`: 既存の `GET /api/courses` と同一の `list[CourseOut]`
- `assignments`: `pending`・`done`・`muted` の3回に分けて叩く必要をなくすため、自分が選択中の全コースの有効課題を **1配列（各要素に `status: "pending" | "done" | "muted"`, `done_source: "manual" | "canvas" | null`, `mismatch: bool`, `is_past: bool`, `quiz_kind: "new" | "classic" | "none" | null`, `has_submission_pdf: bool`, `scheduled_status: str | null` 付き）** で一括返却する！（データ量は数十〜百数十件で Gzip 後わずか 10〜25KB 程度。タブ切替が通信ゼロの 0.000 秒になる。）
- `timetable`: 現在の Q の `WeekTimetable`
- `calendar_days`: 指定範囲（既定は今週月曜〜35日後）の `list[CalendarDay]`（休講・教室変更・補講・試験目安・予定すべてマージ済み）
- `class_notices`: これからの休講・補講・教室変更 `list[ClassNotice]`
- `portal_messages_meta`: 公開対象の大学お知らせ最新 50 件の一覧（本文は開いた時またはバックグラウンドでキャッシュ）
- `patch_notes`: `patch_notes.json` の最新 20 件
- `syllabus_etag`: `syllabus_courses` テーブルの件数と最新 `fetched_at` から計算した短いハッシュ文字列（端末側の保持値と違えば裏で `GET /api/ios/syllabus-bundle` を1回だけ取得してローカル FTS5 を再構築する）

#### `GET /api/ios/widget-summary`
WidgetKit のメモリ上限（30MB）と高速描画を守るため、**2KB 未満** の最小 JSON を 5ms 以内で返す：
```json
{
  "generated_at": "2026-12-17T04:05:00Z",
  "pending_total": 4,
  "urgent_count_24h": 1,
  "upcoming_assignments": [
    {
      "id": "assignment:162549",
      "title": "第０８回授業内演習",
      "course_name": "構造力学Ⅱ",
      "due_at": "2026-12-17T08:30:00Z",
      "unlock_at": null,
      "quiz_kind": "none",
      "urgency": "red"
    }
  ],
  "today_status": "class",
  "today_label": null,
  "upcoming_classes": [
    {
      "day": "2026-12-17",
      "period_no": 3,
      "start": "13:00",
      "end": "14:30",
      "course_id": 108166,
      "name": "構造力学及び演習Ⅱ",
      "rooms": "39202",
      "status": "normal",
      "room_changed": true,
      "exam_hint": null
    }
  ]
}
```

### 4.2 端末内 `GRDB.swift` データベーススキーマとオフライン操作キュー

保存場所は `Application Support/kadai_local.sqlite`（WAL モード有効、ファイル保護属性 `FileProtectionType.completeUntilFirstUserAuthentication` ＝ 初回ロック解除後はバックグラウンド同期からも読み書き可能）。

**テーブル構成（`DatabaseMigrator` で厳密管理）**：
1. `sync_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)`：`last_synced_at`, `syllabus_etag`, `me_json`, `timetable_json` 等。
2. `assignments`：`id TEXT PRIMARY KEY`, `course_id INTEGER`, `course_name TEXT`, `type TEXT`, `quiz_kind TEXT`, `title TEXT`, `description_html TEXT`, `due_at TEXT`, `unlock_at TEXT`, `html_url TEXT`, `form_urls_json TEXT`, `status TEXT NOT NULL`, `done_source TEXT`, `mismatch INTEGER NOT NULL`, `is_past INTEGER NOT NULL`, `scheduled_status TEXT`, `updated_at TEXT`。
3. `courses`：`id INTEGER PRIMARY KEY`, `name TEXT`, `selected INTEGER`, `term_label TEXT`, `is_current INTEGER`, `is_past INTEGER`, `timetable_json TEXT`, `syllabus_year INTEGER`, `syllabus_code TEXT`。
4. `calendar_days`：`date TEXT PRIMARY KEY`, `payload_json TEXT NOT NULL`。
5. `portal_messages`：`id INTEGER PRIMARY KEY`, `title TEXT`, `sender TEXT`, `received_at TEXT`, `body TEXT`, `attachments_json TEXT`, `urls_json TEXT`。
6. `syllabus_courses` & **`syllabus_fts`（FTS5 仮想テーブル）**：
   ```sql
   CREATE TABLE syllabus_courses (
       year INTEGER NOT NULL,
       code TEXT NOT NULL,
       name TEXT NOT NULL,
       teachers TEXT NOT NULL,
       dept TEXT NOT NULL,
       grade TEXT NOT NULL,
       term_text TEXT NOT NULL,
       slots_text TEXT NOT NULL,
       grading TEXT NOT NULL,
       payload_json TEXT NOT NULL,
       PRIMARY KEY (year, code)
   );
   CREATE VIRTUAL TABLE syllabus_fts USING fts5(
       code, name, teachers, grading, search_body,
       tokenize='trigram'
   );
   ```
   （※SQLite 標準の `trigram` トークナイザを使うことで、日本語の3文字以上の部分一致「構造力」「小テスト」は形態素解析なしで超高速に FTS インデックス検索がヒットし、3文字未満（「構造」など）のクエリだけ `LIKE` にフォールバックすれば 2,400 件を 2ms 以内で検索できる！）
7. `pending_mutations`（オフライン操作キュー）：
   - `id INTEGER PRIMARY KEY AUTOINCREMENT`, `assignment_id TEXT NOT NULL`, `action TEXT NOT NULL`（`"done"` / `"undone"` / `"mute"` / `"unmute"`）, `created_at TEXT NOT NULL`。
   - **同期順序の鉄則（Optimistic UI の巻き戻り防止）**：`SyncEngine.sync()` は **必ず先に `pending_mutations` の未送信キューを順番にサーバーへ送信・消化してから**、`GET /api/ios/sync` を取得してローカルテーブルを更新し、直後に `SharedStorage` の `widget_snapshot_zlib` 更新 → `WidgetCenter.shared.reloadAllTimelines()` → `LocalNotificationAllocator` の再スケジュールを一連のパイプラインとして実行する。
8. `quiz_drafts`（小テスト下書き保護）：
   - `assignment_id TEXT NOT NULL`, `quiz_kind TEXT NOT NULL`, `attempt_key TEXT NOT NULL`, `item_key TEXT NOT NULL`, `identity_hash TEXT NOT NULL`, `response_json TEXT NOT NULL`, `saved_at TEXT NOT NULL`, `PRIMARY KEY (assignment_id, attempt_key, item_key)`。

---

## 第5章 デザインシステムと各画面・PDF・資料機能の SwiftUI 実装仕様

### 5.1 デザインシステム（`KadaiApp/Design/Theme.swift`）

2026-12-27 決定：**この文書を見た目の正本にする。** 当初は `frontend/src/styles.css` のデザイン言語を移植したが、今後は iOS を先に完成させ、最終的に Web 版を iOS の完成形に寄せる。

- **配色（Light / Dark 自動切替 Color Asset）**：
  - 2026-12-27 決定：青をやめ、X.com のような白黒を基調にする（Web 版は後で iOS に寄せる）
  - 画面の明るさは、端末の設定に関係なく最初はダーク。メニューの「画面の色」で「ダーク／ライト／端末の設定に合わせる」に変えられる（`Appearance`。端末ごとの設定で、サーバーには送らない）
  - `bg`: Light `#F7F7F8` / Dark `#000000`
  - `card`: Light `#FFFFFF` / Dark `#16181C`
  - `line`: Light `#E4E5E7` / Dark `#2F3336`（カードは影を付けず、`1px`（`1.0 / UIScreen.main.scale` pt）の繊細な枠線で区切る）
  - `accent`: Light `#0F1419` / Dark `#E7E9EA`（主ボタン・選択中・リンク・補講バッジ）
  - スイッチは Light が黒、Dark が緑（白だとつまみが見えない）
- **ガラスと切り替え**：下部タブは iOS 26 の標準（Liquid Glass）。画面の切り替え（課題の3つ・カレンダーの日週月・Q・お知らせの表示設定・ログインの方法）は標準の segmented `Picker`。課題とカレンダーの上のものは `safeAreaBar` に置き、中身がその下を流れる
  - `dangerRed`: Light `#C4261C` / Dark `#FF6B5E`（24h以内の締切・休講・危険操作）
  - `warningAmber`: Light `#945500` / Dark `#F0B429`（3日以内の締切・教室変更。2026-12-27：この2つ以外には使わない。試験の目安などは灰色の札にし、そのほかの注意は色ではなく記号と太字で出す）
  - 赤と黄の値は `KadaiCore/Support/Palette.swift` に置き、アプリ・ウィジェット・共有の拡張で同じものを使う
- **動き**：「視差効果を減らす」時は演出を省く。VoiceOver・スイッチコントロールでも以下の追加演出を省く。
  - 下のタブは状態を保ち、選んだ画面を18pt下から340msで表示する。ホームと授業の折りたたみは下の行を520msで押し下げ、中の行を70msずつずらして表示する。
  - 教科書だけ青紫からピンクの表紙を460msで拡大し、520msで左へめくる。戻る操作は標準のまま。
  - 「元に戻す」の帯は `Motion.quick` を使う。
  - 未提出の完了時は青紫のチェックが弾み、題名に左から線を引き、行が右へ抜けて下の行が詰まる（約1.3秒）。保存と取り消しは演出を待たない。
  - ホームの絞り込みとカレンダーの日・週・月の切り替えは中身が横へ抜け、選んだ側から行と下地が約70msずつ遅れて入る。
  - ホームとカレンダーから課題詳細を開く時は題名が見出しへ移り、カードが下から順に現れる。通知・ウィジェットからの直接表示と戻る操作は標準の遷移を使う。
  - 起動時の一覧だけ、画面内の見出し・通知カード・行を上から80msずつずらし、右下から0.7秒で表示する。行は白い下地ごと動かし、区切り線は下地に描いて一緒に動かす。最後に締切が最も近い未提出課題の残り時間を一度だけ1.45倍にして戻す。行き先のある起動、VoiceOver、視差効果を減らす設定では省く。
- **起動と状態の保持**：起動画面の下地は黒（`LaunchBackground`。最初の画面の色＝ダークに合わせる）。下のタブとカレンダーの日・週・月は端末に覚えて、起動し直しても同じ所を開く（日付は今日。課題の 3 つの切り替えは毎回「未提出」）。通知や `kadai://` の行き先がある時はそちらを優先する。ログアウトするとタブは「課題」に戻る
- **操作の層の見た目（2026-12-27）**：「元に戻す」の帯、教科書の検索欄と単語・解答の引き出し、予約提出の確認の下帯は、iOS 26 のガラス（`glassEffect`・`.glass`・`.glassProminent`・`safeAreaBar`）にする。引き出しの中身は不透明の面。引き出しは指に付いて動き、離した位置と速さで「たたむ・中・最大」に落ち着く
- **触覚と読み上げ**：提出済み・提出の成功は `.success`、ミュートなどは軽い `.impact`、失敗は `.error`。「元に戻す」と提出の結果は読み上げにも知らせる。VoiceOver・スイッチコントロールの時は「元に戻す」を時間で消さない
- **画面に出す失敗の言葉**：`UserMessage`。英語の文や内部の詳細は出さず、ログに残す
- **タイポグラフィと角丸・余白**：
  - 余白は 4 の倍数（`4, 8, 12, 16, 24`）。カード内側 `16pt`、カード間 `12pt`、セクション見出し上 `24pt`。
  - 角丸：カード `24pt`（`Theme.cardRadius`）、入力欄などの小さい枠 `12pt`（`Theme.controlRadius`）、タグ・カレンダーマス `6pt`。ボタンはカプセル形。小さいボタンも押せる高さは `44pt`。
  - **「時刻の柱（`WhenColumn`）」部品**：課題一覧・カレンダー予定・お知らせの左端に固定幅の日時カラム（`.monospacedDigit()`）を配置し、視線が縦に真っ直ぐ通るようにする。日付と時刻なら `76pt`、日ごとの見出しの下では時刻だけの `48pt`（どちらも `@ScaledMetric` で文字の大きさに合わせて広がる）。
  - 色は、赤＝24時間以内の時刻と残り時間・休講、黄＝3日以内・教室変更だけに使い、行の背景は塗らない。札（`TagLabel`）はそれ以外を灰色にする。
  - 塗りのボタンは 1 画面に 1 つ（`.prominent(_:)`）。すぐ変わる設定は `Toggle` にして、保存ボタンを置かない。
- **下部タブ構成（4タブ固定）**：
  1. **課題**（SF Symbol: `list.clipboard`）：課題一覧 → 課題詳細 → 提出用 PDF スタジオ / 小テスト受験
  2. **カレンダー**（SF Symbol: `calendar`）：週表示（時間割、初期表示）⇔ 月表示 ⇔ Q時間割表
  3. **授業**（SF Symbol: `graduationcap`）：シラバス検索入口・教科書・コース別授業資料（通常 / 解答表示版 / バックアップ）
  4. **メニュー**（SF Symbol: `line.3.horizontal`）：大学からのお知らせ・せーので席決め・設定・パッチノート・管理コンソール（`is_admin` のみ表示）

### 5.2 課題一覧（ホーム）と課題詳細の実装細則

- **一覧の並び順と折りたたみ（現行仕様と完全一致させること）**：
  - **未提出タブ（`pending`）**：
    1. メインリスト：これから締切が来る課題（`due_at > now`）を締切が近い順（昇順）、その末尾に「締切なし（`due_at == nil`）」。過去の Q のコースであってもこれからの締切ならメインリストに出す。**締切の日（日本時間）ごとに見出しを付ける**（「今日 12/22（火）」「明日 …」「12/24（木） 2日後」「締切なし」）。「今日」だけは、端末内 DB の `calendar_days` にあるこれからの授業（休講・補講・教室変更の札、時限、教室）と予定も時刻順に混ぜて 1 本で出す。計算は `KadaiCore/Lists/DayAgenda.swift`（Web の `agenda.ts` と同じ規則）。残り時間は 24 時間以内の行だけに出す。
    2. 折りたたみ1 `DisclosureGroup("締切を過ぎた未提出（\(overdueCurrent.count)件）")`：今の Q の期限切れ未提出（新しく過ぎたものが上＝`due_at` 降順）。
    3. 折りたたみ2 `DisclosureGroup("過去のQの未提出（\(overduePast.count)件）")`：`is_past == true` かつ期限切れの未提出。
  - **提出済みタブ（`done`）**：**新しい順（`due_at` 降順、締切なしは末尾）**。`is_past == true` は `DisclosureGroup("過去のQの提出済み（N件）")` に分ける。
  - **ミュートタブ（`muted`）**：締切昇順。`is_past == true` は `DisclosureGroup("過去のQのミュート（N件）")` に分ける。
- **ネイティブ操作**：
  - 行は押している間だけ地の色が変わり、詳細から戻った直後は開いた行に目印が少し残る。今日の授業のうち次に行く 1 つ（授業中ならその授業）は「次の授業」「授業中」の札を付け、教室を大きく出す（黄・赤は使わない）。
  - 未提出の行の右端に丸いチェックボタン（44pt）。押すと提出済みになり、下に「元に戻す」を 6 秒出す。スワイプでのミュートにも同じ帯を出す。帯には閉じるボタンがある。
  - 通知が許可されていない時は、未提出の一覧の上に 1 行「締切の通知が届きません」［許可する］［×］を出す（×で3日出さない）。
  - 今日の授業・予定の行を押すと、カレンダーの今日を開く。
  - 同期に失敗した時と、内容が6時間より古い時は「◯時◯分の内容を表示しています」を添える。Canvas の連携が切れた時は「つなぎ直す」を出し、設定の画面をシートで開く。
  - `.swipeActions(edge: .leading, allowsFullSwipe: true)`：「提出済み」（または提出済みタブでは「未提出に戻す」）＋ `.sensoryFeedback(.success, trigger:)`。
  - `.swipeActions(edge: .trailing)`：「ミュート」および PDF 提出対象課題なら「PDF作成」。
  - `.refreshable`：引っ張って更新時に `POST /api/me/canvas/refresh`（連携済みの場合のみ、サーバー側の2分制限に従う）→ `SyncEngine.sync()` を実行。
- **課題詳細**：
  - 上の帯は授業名。本文の題名が上へ隠れたら課題名に替える。
  - 並びは Web と同じ：題名 → 残り時間（大きく）→ 締切・授業名・札 → 「提出する」（Canvas がファイル提出を受け付ける課題すべて。2026-12-27 決定。下の命名規則は構造力学だけ。未連携なら「提出用PDFを作る」、公開前なら「公開されたら提出する」。押すと PDF スタジオが開く）→ フォーム・「Canvasで開く」→ 「提出済みにする」（下に「自分の印だけで、Canvasには送りません」）→ この授業の資料（シートで開く）→ 説明 → Canvas での提出（提出済みなら説明より前）。「ミュートする」は右上のメニュー。予約提出の状態は、スタジオを開かなくても見える所に出す。
  - 小テストで「アプリで受ける」が出る時は、それを主ボタンにする。「Canvasで開く」を塗るのは、アプリで受けられないと分かった時だけ。
  - 説明文 HTML は安全にパースしてネイティブ表示（見出し・箇条書き・強調・リンクを `AttributedString` または軽量ブロック変換で描画）。
  - 抽出済み `form_urls`（Google Forms / Microsoft Forms）は操作のいちばん上のボタンにする（未提出なら塗り）。
  - 「Canvas で開く」ボタン：連携済み・運用者の場合は `POST /api/assignments/{id}/canvas-open` を呼んでワンタイム自動ログイン URL を取得し、`SFSafariViewController` で開く（失敗時は通常の `html_url` にフォールバック）。
  - 「Canvas での提出」カード：連携済みの場合は詳細表示時に `GET /api/assignments/{id}/my-submission` を非同期取得し、提出済みファイル名（命名ミスにすぐ気づけるよう等幅・折り返し表示）・提出日時・試行回数・採点スコア・評価・先生からのコメント全件を表示。
  - 「Dynamic Island にピン留め」ボタン：この課題の Live Activity を即座にローカル起動する。Live Activity は8時間で打ち切られるため、締切まで8時間以内の課題にだけ出し、出せなかった時は理由を知らせる（オフなら「設定を開く」を付ける）。

- **他の授業のファイル提出（2026-12-27 決定）**：詳細 API の `accepts_upload` が真で Canvas 連携済みなら、ファイルや写真を選んでアプリ内で提出まで行う（`spec.md` の同じ機能と合わせる。名前の決まりはない）。
- **App Icon（2026-12-27 決定）**：今の青いアイコンから作り直す。
- **Spotlight（2026-12-27 決定）**：まず作って試す。Core Spotlight で未提出の課題だけを索引し（題名・科目・締切）、選ぶと詳細を開く。提出済み・ミュート・ログアウト・401 で消す（`App/SpotlightIndex.swift`、載せる内容は `KadaiCore/Lists/SpotlightPlan.swift`）。

### 5.3 提出用 PDF スタジオ ＆ 構造力学ファイル名生成（`SubmissionNaming.swift`）

現行 `frontend/src/submission.ts` のロジックを **1文字の狂いもなく** `KadaiCore/Sources/KadaiCore/Submission/SubmissionNaming.swift` に実装する。

**厳密な命名仕様（単体テスト必須）**：
- 正規化：入力文字列に Unicode NFKC 正規化（`precomposedStringWithCompatibilityMapping`）をかけ、全角空白 `\u{3000}` を半角空白に置換し `trim` する。
- 対象判定（`parseSubmission(courseName:title:type:)`）：
  - `type == "assignment"` かつ 正規化後の `courseName` に `"構造力学"` を含む場合のみ対象（クイズ等は対象外）。
  - 正規化後の `title` が `^第\s*(\d+)\s*回\s*授業内演習$` に一致 → `.exercise(lecture: Int)`（最大 20 枚）
  - 正規化後の `title` が `(?i)^課題\s*No\.?\s*(\d+)$` に一致 → `.kadai(no: Int)`（最大 1 枚）
- 全角数字変換（`toFullWidthNumber(_ n: Int)`）：先頭ゼロを落とした十進文字列の各桁 `0`〜`9`（ASCII `0x30`〜`0x39`）に `0xFEE0` を加算して `０`〜`９` に変換する（例：`02` → `2` → `２`、`12` → `１２`）。
- ファイル名組み立て（学生番号下5桁 `studentNumber` は `^\d{5}$` 半角数字のみ、**ハイフンは全角 `－` (`\u{FF0D}`)**、**`Ｎｏ．` もすべて全角 (`\u{FF2E}\u{FF4F}\u{FF0E}`)**）：
  - `.kadai(no)` → `["\(studentNumber)－Ｎｏ．\(toFullWidthNumber(no)).pdf"]`
  - `.exercise(lecture)` で枚数 `count == 1` → `["\(studentNumber)－第\(toFullWidthNumber(lecture))回.pdf"]`（※1枚の時は絶対に `－Ｎｏ．１` を付けない！）
  - `.exercise(lecture)` で枚数 `count >= 2` → `(1...count).map { "\(studentNumber)－第\(toFullWidthNumber(lecture))回－Ｎｏ．\(toFullWidthNumber($0)).pdf" }`

**2つの画像取り込みモードと PDF 生成（すべてオンデバイス完結・サーバー非送信）**：
1. **書類スキャンモード（推奨新機能）**：`VisionKit.VNDocumentCameraViewController` を起動。机の上の答案用紙の四隅自動検出・台形補正・影除去を行った複数ページの `UIImage` を一括取得する。
2. **無加工写真モード（現行互換）**：`PhotosPicker` でカメラロールから選択。`UIGraphicsImageRenderer`（または `CGContext`）で EXIF Orientation を正立方向に焼き直し、総画素数が `16,700,000` 画素（16.7MP）を超える場合のみアスペクト比を維持して縮小する。
3. **1枚＝1 PDF ファイル生成**：`PDFKit.PDFPage(image:)` → `PDFDocument` で 1 枚ごとに独立した PDF バイナリ（先頭 `%PDF-`、合計 20MB 以下になるよう JPEG 圧縮品質 `0.82` を基準とし、20MB 超過時のみ `0.65` に自動再圧縮）をメモリ上で生成し、`PDFView` で実物プレビューを表示する。
4. **提出 / 予約提出 / 共有の分岐**：
   - `unlock_at > now`（ロック中）かつ Canvas 連携有効 → **「解放されたら自動で提出する」** ボタンのみ表示。押下時に必ず PDF プレビューと公開日時（JST）の確認シートを出し、確定で `POST /api/assignments/{id}/schedule-submit`（multipart）へ送信。予約中は状態カードと「予約を取り消す」（`DELETE`）を表示。
   - 解放済み かつ Canvas 連携有効（または運用者トークン有効）→ **「Canvas に提出する」** ボタン。課題名と全ファイル名の最終確認ダイアログ後に `POST /api/assignments/{id}/submit` へ送信。送信成功後は同一 PDF セットでの二重押下をロックし、即座にローカル状態を `done (canvas)` に更新。
   - Canvas 未連携 → `ShareLink` / `UIActivityViewController` を 1 タップで開き、Canvas Student アプリ等へ直接渡す（Web のような2段階ボタン制限は不要）。

### 5.4 Share Extension（`KadaiShareExtension`）の完結設計

iOS の「写真」アプリや外部スキャナアプリ、「ファイル」アプリで画像・PDF を選択し、共有メニューから **「課題リマインダーで提出」** を選んだ時の処理：
1. `SharedStorage.shared` から Bearer トークンと `student_number_v2` を読み取る（未ログインなら案内を表示）。
2. `GET /api/ios/widget-summary`（または `/api/assignments?status=pending`）で提出可能な構造力学等の未提出課題リストを即座に取得してピッカー表示。
3. 課題を選ぶと自動で `31356－第２回.pdf` 等の名前を付与してプレビュー表示し、Share Extension シート内から直接 `POST /api/assignments/{id}/submit`（ロック中なら `schedule-submit`）へアップロードして完了ハプティクスを鳴らす。メインアプリを起動し直す手間すら不要。
4. 候補に出るのは画像と PDF だけの時（合わせて20件まで）。混ざっていれば PDF だけを使って知らせる。写真は圧縮したまま持ち（大きいものは縮める）、送信中は閉じられない。提出できた課題はウィジェットの要約から外す。すでに自動提出の予約がある課題は、共有からは重ねて予約できない。アプリの提出でも写真は縮めた形で持ち（原寸は持たない）、1枚でも読めなければ追加しない。

### 5.5 授業資料・解答表示版・バックアップ・教科書 `PDFKit` ビューア

- **授業タブの並び（Web と同じ）**：教科書 → 「今のQの授業」（週のはじめの時限順。行に曜日時限と教室、閉じている時はその下に最新の資料 1 件＝`GET /api/materials/latest`）→ 端末に保存済み → 終わったQ・前年度の資料（折りたたみ）→ シラバス。
- **カレンダーの見た目（2026-12-27）**：
  - 右上に「時間割」（クォーターごとの時間割）と「＋」。
  - 週の時間割は、マスの中で教室を先に出し、空いているコマには地も枠も付けない（授業がない日は、最初の行の言葉で示す）。
  - 日・週・月のどれでも、本文を横に払うと前後へ移る（矢印も残す。動き出しが横の時だけ反応する＝`HorizontalSwipe`）。
  - 月表示の授業がない日は、理由の言葉を必ず出す。凡例は印（未提出の締切・提出済み）と「期間外・土日」だけ。
  - 授業の日の詳細には「この授業の資料」を置く。
  - 時間割のマスと月のマスは、読み上げで曜日・時限・日付と状態を言う（`CalendarPresentation`）。
- **お知らせの新着**：同期で届いた番号を、端末で見た番号と比べて数える（サーバーには送らない）。メニューのタブに件数の印、メニューの行に「新しいお知らせがN件あります」、一覧でははじめて見る行に「新着」。一覧を開くと消える。初めて受け取った分は数えない。
- **圏外**：休講・教室変更、大学からのお知らせの一覧（本文は除く）、パッチノート、今のQの時間割は、同期で端末に残した分を先に出し、取り直せない時は時刻を添える。
- **受講するコースを選ぶ画面はない**（受講に合わせてサーバーが決める。2026-12-27）。Canvas と連携していないメンバーには、ログイン後に連携の画面（`CanvasSettingsView`）とアカウントの設定だけを出す（`me.canvas_required`）。
- **設定**：通知のスイッチと深夜の時刻は `PATCH /api/me` ですぐ保存し、端末に予約した締切の通知も組み直す。圏外などで変えられない時は元に戻して知らせる。
- **一覧と優先取得ルール（[spec.md](file:///c:/Users/jks20/Downloads/課題PWA/docs/spec.md#L283) 準拠）**：
  - コースごとの資料一覧は `GET /api/courses/{id}/materials` を使用し、モジュール別資料・その他ファイル・解答表示版（`unblocked`）・バックアップ版（`backups`）を整理して表示。
  - バックアップが存在し、かつ（ロック中であるか、Canvas 側の現在版と signature が一致する場合）は、高速なサーバーコピー `GET /api/backups/{id}` から取得する。
- **オフライン・ピン留めキャッシュ**：
  - 開いた資料と自動保存の教科書は `Library/Caches/OfflineMaterials/`（端末の空きが減ると iOS が消せる）。**ピン留めした分**は、解答と一緒に `Library/Application Support/OfflineMaterials/` に移し、iCloud バックアップから外す。索引と、圏外で出す一覧の控えも後者に置く（以前の版の分は起動時に移す。索引が読めない時は、置いてあるファイルから作り直す）。解除すると Caches に戻る。設定画面に合計サイズ表示と一括削除を設ける。
  - 一覧（教科書・授業の資料・最新の資料）は最後に取れた内容を端末に残し、取り直せない時は時刻を添えて出す。保存済みの行には「保存済み」を出し、圏外では「端末に保存済み」を上に置く。教科書の自動保存は、単語と解答も一緒に保存する。
  - 保存した版より、一覧の大きさか更新日時が新しければ取り直す。取り直せない時は保存してある版を出して、その旨を添える。従量制の回線の教科書は、勝手に取り直さず聞く。メニューの「取り直す」でも取り直せる。壊れたファイルは保存せず、開けない時は取り直しを案内する。
  - 読んでいたページは資料ごとに覚え、次に開く時もそこから始める。
  - ログアウトと登録の削除では、保存した資料・解答・一覧の控え・読んでいたページ・学生番号を消す（認証切れでは残し、別の人が入った時に消す）。
- **ネイティブ `PDFKit` ビューア（`NativePdfViewer.swift`）**：
  - `PDFView`（`autoScales = true`, `displayMode = .singlePageContinuous`, `displayDirection = .vertical`, `usePageViewController(false)`）を使用。
  - 上部バー：戻るボタン、ファイル名、現在ページ / 総ページ数バッジ（タップでページ番号ジャンプ入力）、PDF 内テキスト検索ボタン（`PDFDocument.findString` ハイライト）、目次アウトラインボタン（`PDFDocument.outlineRoot` がある場合）、共有・ファイル保存ボタン。
  - 読んでいる間はタブバーを隠す。検索は今のページ以降の一致から見せ、0 件は「見つかりません」、500 件で打ち切った時は「500件以上」と出す。「QuickLook で表示」は表示だけで、書き込みは付けない。
  - 保存前の教科書は 1 ページずつ出す。次のページが届くまで前のページを残し、前後 1 ページを先に取り、横になぞっても送れる。
  - 教科書（180MB 超）：ストリーミング閲覧時は一旦テンポラリへのプログレッシブダウンロード（`URLSessionDownloadTask` + 進捗バー）またはローカルキャッシュ保存を行い、`PDFDocument(url: localFileURL)` でメモリマップド読み込みさせる（メモリ上に全バイト展開しないため 200MB 超でも RAM 消費は数十 MB で絶対にクラッシュしない）。
- **『理工系学生のための基礎英語Ⅰ』紙面ページ連動シート（`TextbookCompanionSheet.swift`）**：
  - 教科書を開いた際、`GET /api/textbooks/answers?name=<name>` を非同期取得する。
  - `NotificationCenter.default.publisher(for: .PDFViewPageChanged, object: pdfView)` を購読し、`let paperPage = pdfView.currentPage?.label`（PDF 内部の `/PageLabels` 紙面ページ番号！）を取得する。
  - 取得した `answers` 辞書に `paperPage` のエントリが存在するページでは、画面下部に非モーダルシート（`.presentationDetents([.height(64), .fraction(0.42), .large])` かつ `.presentationBackgroundInteraction(.enabled(upThrough: .fraction(0.42)))`）を自動表示する。
  - 背景の教科書 PDF を自由にスクロール・ピンチズームしながら、下部シートでそのページの「本文の単語（カタカナ読み・品詞・意味）」や「Practice A/B/C 解答例」を参照でき、さらに英単語行をタップすると `AVSpeechSynthesizer`（`AVSpeechSynthesisVoice(language: "en-US")`, `rate = 0.47`）でネイティブ発音を読み上げる。

---

## 第6章 完全ネイティブ小テスト受験エンジン（New Quizzes & Classic Quizzes）

小テストの提出は取り消せないため、現行 `frontend/src/quiz/` と `backend/app/quiz_*.py` で積み上げたすべての安全装置を `KadaiCore/Sources/KadaiCore/Quiz/` に完全移植する。

### 6.1 受験開始前のゲートと安全確認

- 課題・受験画面の Safari を閉じた時と、Canvas・フォームを外部で開いて前面に戻った時は、連携済みなら Canvas 取得 → 同期 → 表示中の提出状況の再取得を行う。
- 手動更新と端末の1分枠を共有する。実行中は合流し、制限中の画面終了・復帰は残り時間後に1回だけ実行する。通常の前面復帰は従来どおり syncIfStale を使う。
- 同期の quiz_version（端末 DB v4、旧サーバーでは nil）が変わると公開前・ロック・点数固定の保存内容を無効にする。サーバーの条件保持は60秒、失敗・公開前は30秒。

1. 課題詳細の小テストカードで `GET /api/assignments/{id}/quiz-info` と（有効なら）`GET /api/assignments/{id}/quiz-answers`、`GET /api/assignments/{id}/quiz-responses` を取得。
   - 同期した課題の `unlockAt` が未来なら、初回だけ `quiz-info` と `my-submission` を取得し、両応答を課題別の `sync_meta` に保存して表示する（ログアウトで消去）。公開前は受験を無効にし、「もう一度確認」または公開時刻の到来で両方を取り直す。
   - 公開前・ロック・点数固定のいずれも、同期した公開日時・締切・題名・説明・Canvas 更新日時の変更で保存内容を破棄する。詳細表示中も同期変更や公開時刻の到来に合わせて再取得する。保存内容を破棄して取り直す際は `quiz-info?refresh=true` でサーバーの一時キャッシュも使わず Canvas に確認する。同期の `canvas_updated_at` は端末 DB の v3 で追加し、旧サーバーで省略された場合は nil とする。
   - `locked` の条件は取得から1時間、または取得後に公開時刻を迎えるまで再利用。「もう一度確認」で再取得する。
   - 提出が取得可能で `graded == true` かつ点数があり、回数を使い切ったか `lockAt` が過去なら両応答を丸ごと保存し、点数・評価・提出日時・ファイル名・コメントを表示する。受験ボタンを隠す。提出を再取得したら保存内容も更新し、固定条件を満たさなくなったら固定を解除する。「最新を確認」で破棄して両方を取り直す。
2. 以下のいずれかに該当する場合は「アプリ内受験」ボタンを出さず（または無効化し理由を明示し）、「Canvas で受ける」（`canvas-open` 自動ログイン URL）のみ案内する：
   - 時間制限あり / アクセスコードあり / IP 制限あり / 複数セッション検出あり / 「1問ずつ表示で戻れない」設定
   - 開始後に未対応の設問形式（ファイル提出・計算式・未知の slug 等）が 1 問でも見つかった場合も、その場で提出ボタンを封印し「Canvas で続きを回答してください」と安全に引き継ぐ。
3. 受験開始（New Quizzes の `PATCH` / Classic の開始 API）は試行回数を 1 回消費するため、必ず残り回数（特に「1回のみ」「残り1回」は赤枠警告）と確認チェック付きのダイアログで本人が明示的に押した時だけ呼ぶ。進行中（`in_progress`）のセッションが既にあれば新規消費せず再開する。

### 6.2 New Quizzes 直接通信（`NqNativeClient.swift`）

- 起動：`POST /api/assignments/{id}/quiz-launch` を呼び、LTI の `lti_origin`, `access_token`, `account_uuid`, `participant_session_id` 等を **メモリ上の変数のみ** で受け取る（Keychain・DB・ログには絶対書かない）。
- **オリジン検証**：通信先 URL は必ず `scheme == "https"` かつ `host.lowercased().hasSuffix(".instructure.com")` であることをリクエスト前に毎回検査し、違反時は即座に通信を拒否する（`nqClient.ts` の `assertAllowedOrigin` と同一）。
- 端末の `URLSession`（Cookie 非共有の `ephemeral` 設定）から直接 LTI / Quiz API を呼び、問題全ページ取得（ページ上限 50・循環検出・総問題数一致確認）・`submit`・`PATCH needs_grading`・結果ポーリングを行う。AWS Kinesis / WebSocket テレメトリは送信しない。

### 6.3 Version 2 厳密照合（`AnswerIdentityV2.swift`）の完全再現仕様

共有された正答（`GET /api/assignments/{id}/quiz-answers`）を現在の問題に対応付ける際、問題順や選択肢シャッフルに騙されて誤った選択肢を自動入力しないよう、`frontend/src/quiz/sharedAnswers.ts` の `AnswerIdentity`（`version: 2`）を **完全に同一の正規化アルゴリズム** で実装する：

1. 構成要素：`version: 2`, `id`, `body`, `slug`, ID昇順ソート済みの `choices: [[id, item_body]]`, `blanks: [[id, answer_type, sorted_choices]]`, `context`（`stimulus`, `stimulus_key`, `properties`, `response_type`, `choices`/`blanks`/`shuffled_order` を除いた `settings`）。
2. **画像 URL の署名パラメータ除外（`matchingIdentity`）**：
   HTML 文字列内の `<img ... src="...">` について、`https://` URL をパースし、配信元ホストとパスが以下の3パターンのいずれかに一致し、かつ対象署名クエリキーが含まれる場合のみ、その署名キーだけを削除して残りのクエリキーを辞書順ソートする（別ファイルや別ホストの画像を絶対に同一視しない）：
   - `*.cloudfront.net` → `["Signature", "Policy", "Key-Pair-Id", "Expires"]` を除外
   - `*.instructure.com` かつパスが `/files/\d+(/|$)` → `["verifier", "download_frd"]` を除外
   - `*.inscloudgate.net` かつパスが `^/files/[0-9a-f-]{36}/` → `["token"]` を除外（2026-12-11 実測の受験者別トークン差異対応）
3. キーを辞書順ソートした Canonical JSON 文字列で一致判定し、候補の回答内容が 1 通りに定まらない（競合がある）場合は自動選択を行わない。

### 6.4 SwiftUI ネイティブ設問コンポーネントと「みんなの回答」・一括入力

- 詳細は採点済みの点数を大きく表示し、再受験できる時だけ「もう一度受ける」を添える。確定分は保存値を使う。共有可能な時だけメニューの「小テスト」に「みんなの回答」のスイッチを出す。
- **対応設問 UI**：
  - 単一選択・正誤：ネイティブ選択行カード（タップで即選択＋軽い `.sensoryFeedback(.selection)`）
  - 複数選択：チェックボックス行カード
  - 数値・短答・記述・記入式穴埋め：キーボード種別最適化済み `TextField` / `TextEditor`（数値でも指数表記やマイナスが入るため標準または `numbersAndPunctuation` キーボード＋「完了」ツールバーボタン）
  - 選択式穴埋め・複数ドロップダウン：SwiftUI `Menu` / `Picker`
  - 並べ替え（Ordering）：ドラッグハンドル付き `List` / `ReorderableForEach`
  - 組み合わせ（Matching）・カテゴリ分け：問いごとのドロップダウン `Menu` 選択
  - ホットスポット：画像上のタップ正規化座標 `(x, y)` ピン表示（ピンチズーム対応）
  - 画像読み込み：`*.instructure.com`, `*.cloudfront.net`, `*.amazonaws.com`, `*.inscloudgate.net` の `https` のみ許可（リファラを送らない `URLRequest` で取得）。
- **設問直下の共有パネル**：
  - 正解が確認済みの場合は緑バッジで `正解: ...`、未確定で「みんなの回答」がある場合は `多数派: ...（N人中M人・XX% / 正解かは未確認）` と選択肢別プログレスバー、「詳細を見る」シート（連携メンバーの表示名・得点・各回答一覧）を表示。
- **一括入力と二重確認提出**：
  - New Quizzes（`?shared=1` 導線含む）および Classic（`GET /api/assignments/{id}/quiz-responses/verified` による全問 `correct: true` 確認済み回答の一括入力）ともに、自動入力の直後に **全設問の入力内容一覧と注意書きを含む最終確認シート** を表示し、「はい、この回答で提出する」を押した瞬間に再度問題・正答の整合性を検証してから提出する。通信エラー時は下書きと画面入力を 100% 維持する。

---

## 第7章 WidgetKit・Live Activity・AppIntents・管理画面・せーので席決め

### 7.1 WidgetKit（ホーム画面 Interactive Widgets ＆ ロック画面 Widgets）

1. **未提出課題ウィジェット（`UpcomingAssignmentsWidget`：Small / Medium / Large）**：
   - データ取得：まず `SharedStorage` の `widget_summary_zlib`（アプリが同期のたびに保存する `widget-summary` の中身）を即時展開し、`TimelineProvider.getTimeline` 内で 30 分以上経過していれば `GET /api/ios/widget-summary` を叩いて Keychain キャッシュも更新する。
   - **Interactive ボタン（iOS 17+ `Button(intent: MarkAssignmentDoneIntent(assignmentId: ...))`）**：
     - ウィジェット上の各課題の左にある丸チェックボタンを押すと、アプリを起動せずに `MarkAssignmentDoneIntent.perform()` が走り、`PUT /api/assignments/{id}/done` を送信＆Keychain スナップショットを更新してその場でウィジェットから消込完了する。
2. **今日の授業・次の教室ウィジェット（`NextClassWidget`：Small / Medium）**：
   - 次の時限の科目名・開始時刻・**教室番号（ポータルの教室変更があれば黄色強調バッジ、休講なら赤取り消し線）**・シラバスの「試験?」バッジを大きく表示。講義室移動中にロック解除するだけで次の教室が分かる。
3. **ロック画面ウィジェット（`accessoryRectangular`, `accessoryInline`, `accessoryCircular`）**：
   - 時計の下に `構造力学Ⅱ あと2時間15分` または `次 3限: 39202 (変更)` をコンパクトに表示。

> 実装（2026-12-27）：丸ボタンの `MarkAssignmentDoneIntent` は `LiveActivityIntent` にして、アプリのプロセスで動かす（端末の DB・通知の組み直し・圏外の再送をそのまま使える）。ウィジェットの締切は、古くならないよう残り時間ではなく日時で出す。締切のカウントダウンは、同じ課題を自動では 1 回だけ出す（本人が消したものをまた出さない。ショートカットや Siri で頼んだ時は出し直し、結果を言葉で返す）。締切を過ぎた表示は `isStale` で灰色の「締切を過ぎました」にする。固定の Bundle ID の証明書では署名時に拡張（`PlugIns`）が外れるため、ウィジェットとカウントダウンは使えない（アプリ側はカウントダウンのボタンと設定を隠す。CI の `ci_prepare_signing.py` は拡張を外すことになったら失敗する。承知で外す時は `--allow-missing-extensions`）。
>
> 丸ボタンで提出済みにした後は、5分間「元に戻す」の行を出す。要約が3時間より古い時は「○時点」を添え、授業の情報が生成日の翌日を過ぎていれば「授業はありません」と断定しない。締切を過ぎて一覧から外れた未提出が残る時は件数を出して「アプリで確認してください」とする。タップすると課題・時間割の画面を開く。判断は `KadaiCore/Widgets/WidgetPresentation.swift`。

### 7.2 Dynamic Island & Live Activity（`DeadlineLiveActivity.swift`）

- `NSSupportsLiveActivities = true` による **ローカル開始方式**（APNs 不要）。
- **通信ゼロの秒単位カウントダウン**：
  SwiftUI の **`Text(timerInterval: Date.now...attributes.dueAt, countsDown: true)`** を使用する。これは iOS のシステムプロセス（SpringBoard）側が時刻範囲から直接毎秒レンダリングするため、**バックグラウンド通信もアプリの CPU 起動も 0 回** で最大 8 時間（終了後さらに 4 時間表示）1秒刻みのカウントダウンが動き続ける。
- **起動トリガー（3経路）**：
  1. 課題詳細画面の「Dynamic Island にピン留め」ボタン（手動で今から集中したい課題や、解放待ちの予約提出課題を表示）。
  2. アプリ起動・フォアグラウンド復帰時に「締切まで 3 時間以内の未提出課題」があれば自動で Live Activity を開始（設定でオンオフ可、既に同じ課題の Activity が稼働中なら重複起動しない）。
  3. **`StartUrgentLiveActivityIntent`（`LiveActivityIntent` 準拠）**：iOS 標準「ショートカット」アプリの時刻オートメーション（例：毎日 08:00 / 12:30 / 18:00）に登録しておけば、アプリを一度も開かなくても締切直前の課題があれば自動で Dynamic Island に出現する。

### 7.3 運用者専用「管理コンソール」（`AdminConsoleView` + Face ID 保護）

- `me.is_admin == true` のユーザーにのみメニュータブに「管理コンソール」行を表示する。
- 画面を開く際、`LocalAuthentication.LAContext().evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "運用者管理画面を開く")`（Face ID / Touch ID、失敗時パスコード）を要求し、バックグラウンドに移ったら再ロックする（設定でオンオフ可）。
- 現行 Web 管理画面の全機能をネイティブ実装する：
  1. **稼働状況**：最終取得時刻、直近エラー、登録者数、通知有効数（Web Push + Bark 合算）、運用者・メンバーのトークン自動延長状態、パッチノート試験通知送信ボタン（`POST /api/patch-notes/test-push` ※全員送信の `PATCH_NOTIFY_ID` は誤爆防止のため従来通り `.env` 明示ルールを守る）。
  2. **大学ポータル管理**：最終取り込み時刻、手動「今すぐ取得」（`POST /api/admin/portal/sync`）、お知らせごとの公開設定（`auto` / `show` / `hide`）セグメント切替。
  3. **コース・日程管理**：コースの表示名変更・非表示、1Q〜4Q 期間編集（`PUT /api/admin/quarters`）、大学授業日程（`academic_days`）の追加・削除。
  4. **メンバー管理**：選択コースの確認・代理変更、機種変更救済用 24 時間ワンタイムコード発行（`POST /api/admin/users/{id}/device-code` → 1タップで LINE 共有コピー）、オンデマンド Canvas プロフィール照会（DB 非保存）、メンバー削除。
  5. **ブロック管理**　削除時に記録した Canvas 利用者IDの一覧とブロック解除。

> 実装（2026-12-27）：管理画面はアプリの「メニュー → 管理」。タブは「状況・コース・メンバー・ブロック・授業日程」（新しいデザインにする前の Web 版の管理画面と同じ区切り）。大学ポータルと学部時間割は「状況」に置く。

### 7.4 「せーので席決め」リアルタイム SSE ＋ `CoreHaptics` 演出

- **バックエンド追加（`backend/app/api/seat.py`）**：
  - 既存の全 REST API（`POST /api/seat/rooms`, `GET`, `/join`, `/leave`, `/start`, `/pick`, `/reset`）は 1 ミリも変えない（Web 版 `/seat/` から参加する飲み会メンバーと完全互換で同じ部屋に入れる！）。
  - 追加するのは **`GET /api/seat/rooms/{code}/stream`（Server-Sent Events）** のみ。uvicorn は単一ワーカープロセスであるため、`seat_game.py` で部屋の状態が変化（参加・レディ・判定・リセット）するたびに部屋ごとの `asyncio.Event`（または `asyncio.Queue` 購読リスト）へ変更通知をブロードキャストし、SSE で最新状態 JSON を即時ストリーム配信する（15秒ごとの `: keepalive` コメント送信、切断時自動クリーンアップ）。
- **iOS ネイティブ画面（`SeatGameView`）**：
  - 招待共有：`https://<DOMAIN>/seat/#<code>.<key>` の Web URL（アプリを持っていない友人全員が LINE からそのままブラウザで参加できる！）と QR コードをその場で表示・共有。また `kadai://seat?room=<code>&key=<key>` でも直接開ける。
  - `CoreHaptics` 演出：
    - 他の参加者が「レディ」になるたびに小気味よい短振動。
    - 全員がレディになりターン判定が確定した瞬間、`CHHapticEngine` で **0.6秒間のドラムロール漸増パルス → 自分の席が決定したら重厚な成功ダブルタップ振動／かぶって弾かれたら鋭いバウンス振動** を再生し、作戦ボード（人×ターン履歴・強気チップ・禁止席・向かい/隣表示）をアニメーション更新する。

---

## 第8章 開発ステップ（`I-0` 〜 `I-8`）と実装・テスト進行手順

`CLAUDE.md` の原則に従い、**必ず `I-0` から順番に 1 ステップずつ計画提示 → 合意 → 実装 → テスト確認 → Git コミット** で進める。無関係な変更を混ぜず、各ステップで `sh scripts/check_clean_build.sh` が通ることを必須とする。

> **見た目の手本と残りの進め方（2026-12-26 決定）**：iPhone アプリは、大きなデザイン変更をする前の Web 版（git の目印 `old-design`）を手本に、画面・言葉・配色をそろえる。残りは次の順で作る：① 今ある画面の見た目とメニュー → ② カレンダー・予定 → ③ お知らせ・更新履歴 → ④ 設定の残り → ⑤ 小テスト（自分で解いて提出する部分）→ ⑥ ウィジェット・カウントダウン・管理。
> - **小テスト（I-7）のうち、自動受験・自動提出、他の人の回答の一括入力、解いている最中の「共有された正答／みんなの回答」は iPhone アプリには入れない。** I-7・6.3・6.4 の該当部分は作らない。
> - 「せーので席決め」は Web 版へのリンクのままにする（I-8 のネイティブ版は作らない）。
> - 画面の確認は、DEBUG ビルドのダミーデータで行う（`-kadai-demo 1 -kadai-link kadai://menu` を付けて起動。`ios/KadaiApp/App/DemoMode.swift`）。本番のサーバーにはつながらない。

### Step I-0：GBox 購入署名検査・XcodeGen 最小構成・実機プロトタイプ検証
- **目的**：本設計の技術的前提4点（① GBox 購入署名でのビルド＆インストール、② 動的 Team ID `SharedStorage` による Main App ⇔ Widget データ共有、③ ローカル起動 Live Activity の `Text(timerInterval:)` 通信ゼロ秒単位カウントダウン、④ `kadai://` URL スキームによるディープリンク起動）を、本格実装の前に最小アプリで実機実証する。
- **作成ファイル**：
  - `scripts/inspect_provision.py`（`.mobileprovision` の Entitlements 解析ツール、秘密情報は非出力）
  - `.gitignore` 更新（`.certs/`, `ios/*.xcodeproj`, `ios/DerivedData/`, `*.ipa`, `*.p12`, `*.mobileprovision` を除外）
  - `ios/project.yml`, `ios/Config/*.entitlements`
  - `ios/Packages/KadaiCore/Package.swift` + `SharedStorage.swift` + 単体テスト
  - `ios/KadaiApp/`（Keychain 書き込みテスト・仮 Live Activity 30分タイマー起動ボタン・ディープリンク受信表示のみの検証画面）
  - `ios/KadaiWidgets/`（Keychain から読んだ文字列を表示する仮 Widget + 仮 Live Activity UI）
  - `.github/workflows/ios-build.yml`（未署名 IPA ＋ Secrets 設定時の購入署名 IPA 出力）
- **完了条件**：GitHub Actions で `.ipa` が生成され、運用者の iPhone に購入署名でインストールでき、ホーム画面 Widget 表示・Live Activity の秒単位カウントダウン（機内モードでも減り続けること）・Safari やメモからの `kadai://test` 起動を実機で確認し、結果を `docs/spec.md` に記録する。

### Step I-1：バックエンド拡張（Bearer 認証・`0025_ios_devices`・`bark-server`・ハイブリッド通知）
- **変更・作成ファイル**：
  - `docker-compose.yml`, `Caddyfile`, `.env.example`, `CLAUDE.md`（環境変数 `BARK_INTERNAL_URL`, `IOS_REPO_TOKEN` 追記）
  - `backend/alembic/versions/0025_ios_devices.py`, `backend/app/models.py`（`IosDevice`）
  - `backend/app/api/deps.py`（Bearer + Cookie 両対応）
  - `backend/app/bark_push.py`（AES-256-CBC E2EE 暗号化、`web_url_to_kadai_url`、Bark HTTP 送信）
  - `backend/app/push.py`, `backend/app/jobs/notify.py`, `backend/app/api/me.py`, `backend/app/api/admin.py`（`IosDevice` 対応、`mute_web_push` 重複防止、`notif_mode` 調停）
  - `backend/app/api/ios.py`（`/api/ios/register`, `/api/ios/device-login`, `/api/ios/devices/pair`, `/api/ios/devices/test-push`, `/api/ios/sync`, `/api/ios/widget-summary`, `/api/ios/syllabus-bundle`, `/api/ios/gbox-repo.json`）
  - `backend/tests/test_ios_api.py`, `backend/tests/test_bark_push.py`
- **完了条件**：マイグレーション `0025` の上げ下げテスト、E2EE 暗号化→復号の一致テスト、時刻注入による通知振り分け・Web Push 重複抑止テスト、`/api/ios/sync` と `/api/ios/widget-summary` が Canvas 通信を一切発生させないことのテストが全て通り、実機の Bark アプリから暗号化テスト通知タップで `kadai://` が開くこと。

### Step I-2：`KadaiCore` パッケージ完成（`GRDB` Local-First DB・差分同期・通知計算・PDF 命名）
- **作成ファイル**：
  - `KadaiCore` 内の全 Codable モデル、`KadaiAPIClient`、`LocalDatabase`（`GRDB` マイグレーション＋`syllabus_fts` trigram 全文検索）、`SyncEngine`（`pending_mutations` 先行消化パイプライン）、`LocalNotificationAllocator`、`SubmissionNaming`。
  - `KadaiCoreTests`（深夜保留境界・64枠上限・オフライン操作リプレイ・構造力学の本番課題名21パターン命名テスト・FTS5 検索テスト）。
  - `scripts/check_clean_build.sh` に `swift` が存在する環境での `swift test --package-path ios/Packages/KadaiCore` 実行（Windows ローカル / CI 連動）を追加。
- **完了条件**：`KadaiCoreTests` が全件通過し、既存のフロントエンド・バックエンド全テストも壊れていないこと。

### Step I-3：認証・課題一覧（ホーム）・課題詳細・Bark ワンタップ設定・インタラクティブ通知
- **実装範囲**：初回登録 / ワンタイムコードログイン（圏外誤ログアウト防止保証）、Bark ペアリングガイド画面、課題一覧（3タブ・折りたたみ・スワイプ提出済み/ミュート・引っ張って Canvas 更新）、課題詳細（フォーム URL ボタン・`canvas-open` 自動ログイン起動・自分の提出＆採点コメント表示・Live Activity ピン留めボタン）、ローカル通知長押しアクション（`MARK_DONE` / `SNOOZE_30M` / `MUTE`）。
- **完了条件**：実機でログイン・一覧操作・オフライン起動 0.0 秒表示・通知バナー長押しからの提出済み更新・Bark プッシュからの該当課題ディープリンク遷移がすべて動作すること。

### Step I-4：ネイティブ提出 PDF スタジオ ＆ `KadaiShareExtension`
- **実装範囲**：`VisionKit` 書類スキャナ、`PhotosPicker` 無加工 EXIF 正規化＆16.7MP 上限リサイズ、ページ並べ替え、学生番号下5桁ローカル管理、`PDFView` 実物プレビュー、直接優先提出、ロック中課題の予約提出＆キャンセル、写真/ファイルアプリの共有シートから直接提出できる `KadaiShareExtension`。
- **完了条件**：実機で書類スキャンおよび写真選択から正しい全角半角ファイル名の PDF が生成され、直接提出・予約提出・Share Extension 提出が動作すること。

> **途中の版での見せ方（2026-12-22）**：まだ作っていない機能を、できているように見せない。試作データのホーム画面ウィジェットは束から外す（I-8 で本物を入れる）。カレンダーのタブとお知らせは、I-6 までは Web 版を開くボタンにする。「実機プロトタイプ検証」は DEBUG ビルドだけに出す。共有からの提出では、これからの締切が近い課題を最初に選び、過ぎた課題には「締切後」と出して確認文でも知らせる。
>
> **監査の直し（2026-12-27）**：「実機プロトタイプ検証」の画面は削除した（Bark の鍵まわりのコードも削除）。認証切れ（401）は通信層で 1 か所にまとめてログアウトする。一度使った端末のログイン画面は「コードでログイン」を先に出し、登録し直さないよう知らせる。受験・入力・スキャンの画面が開いている間は、通知や `kadai://` の行き先を開くのを待たせる。Canvas 連携の直後は、初回の取得が終わるまで一覧に「取得中」と出す（`initialSynced` を見る）。端末の DB を開けず一時保存で動く時は一覧で知らせる。

### Step I-5：授業資料・解答表示版・バックアップ・教科書 `PDFKit` ビューア ＆ シラバス FTS5
- **実装範囲**：授業タブ、コース選択画面、シラバス 2,400 科目オフライン検索画面、資料一覧（通常 / 解答表示版 / バックアップ自動切替＋オフラインキャッシュ保存）、`NativePdfViewer`（目次・検索・ページジャンプ・QuickLook 連携）、基礎英語教科書の `/PageLabels` 連動ハーフモーダル＋`AVSpeechSynthesizer` 英単語発音再生。
- **完了条件**：180MB 教科書の高速表示とメモリ安定性、ページめくりへの英単語・解答シート自動追従、圏外でのシラバス検索と保存済み資料閲覧を実機確認。

### Step I-6：カレンダー・時間割・大学ポータルお知らせ統合
- **実装範囲**：週表示（時間割グリッド）・月カレンダー・Q時間割表、大学授業日程（祝日授業・振替・休暇斜線）、ポータル休講・補講・教室変更オーバーレイ、シラバス「試験?」目安の3アクション（確定・日付修正・消去/復元）、予定作成・編集・参加メンバー選択、大学からのお知らせ一覧＆添付ファイル QuickLook 閲覧。
- **完了条件**：PWA 版のカレンダー・時間割・お知らせと表示内容・操作結果が完全一致すること。

### Step I-7：完全ネイティブ小テスト受験エンジン（New Quizzes & Classic Quizzes）
- **実装範囲**：`NqNativeClient`、`ClassicQuizClient`、`AnswerIdentityV2`（署名 URL 正規化含む）、全対応設問の SwiftUI コンポーネント、1問ごとの `quiz_drafts` 下書き保存＆再開時競合選択 UI、設問直下の「共有された正答 / みんなの回答（集計％＋氏名詳細）」、Classic 確認済み正解の一括入力、最終確認シートからの安全な提出フロー。
- **完了条件**：模擬 LTI / Classic クイズサーバーに対する開始・全設問形式入力・version 2 照合・不一致停止・通信失敗時の回答保持テストが全て通り、実機で閲覧・動作確認できること。

### Step I-8：本番 WidgetKit・Live Activity・AppIntents・管理コンソール・せーので席決め・OTA 導線
- **実装範囲**：Interactive Home Widgets（その場で提出済みチェック可能な課題 Widget ＋ 休講/教室変更反映の次教室 Widget）、ロック画面 Widgets、本番 Live Activity + ショートカット自動化用 `AppIntents` + `CoreSpotlight` インデックス登録、Face ID 保護付き運用者管理コンソール全機能、バックエンド `GET /api/seat/rooms/{code}/stream` (SSE) ＋ `CoreHaptics` 付きネイティブ「せーので席決め」、GBox ソース更新 / アプリ内アップデート案内。
- **完了条件**：全機能の通し確認、バックエンド・フロントエンド・`KadaiCore` 全テスト通過、本番デプロイおよびパッチノート記録。
