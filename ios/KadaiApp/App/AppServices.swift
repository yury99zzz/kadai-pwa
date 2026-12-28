import Foundation
import KadaiCore
import os
import UserNotifications
import WidgetKit

/// アプリ全体で 1 つだけ持つ土台（DB・ログイン情報・同期エンジン）。
/// 通知の長押し操作でアプリがバックグラウンドから起動された時は View が作られないので、画面とは独立して使えるようにしてある。
final class AppServices: @unchecked Sendable {
    /// このアプリのサーバー（利用者に入力させない）
    static let defaultServerURL = URL(string: "https://kadai-nu.duckdns.org")!

    static let shared = AppServices()

    let session: SessionStore
    let db: LocalDatabase
    /// ファイルの DB を開けず、この起動の間だけメモリ上で動いている（画面で知らせる）
    let usesTemporaryDatabase: Bool
    let materialCache: MaterialCacheStore
    let isDemo: Bool
    private let transport: URLSession
    private let lock = NSLock()
    private var cachedEngine: SyncEngine?
    private var cachedEngineURL: URL?

    init(demo: Bool = DemoMode.isOn) {
        isDemo = demo
        if demo {
            let config = URLSessionConfiguration.ephemeral
            config.protocolClasses = [DemoServer.self]
            transport = URLSession(configuration: config)
            materialCache = MaterialCacheStore(directory: FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString))
            // 画面の確認用：ダミーのサーバーと、端末に残らない DB で動かす（本番には触れない）
            session = DemoMode.start()
            db = try! LocalDatabase.inMemory()
            usesTemporaryDatabase = false
            return
        }
        transport = .shared
        materialCache = MaterialCacheStore()
        UserDefaults.standard.removeObject(forKey: "apns_token")
        session = SessionStore()
        let fm = FileManager.default
        let dir = (try? fm.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? fm.temporaryDirectory
        let path = dir.appendingPathComponent("kadai_local.sqlite").path
        do {
            db = try LocalDatabase.open(path: path)
            usesTemporaryDatabase = false
        } catch {
            // ファイルを開けない異常時でも落とさない（この起動の間だけメモリ上で動く）
            Logger(subsystem: Bundle.main.bundleIdentifier ?? "kadai", category: "db")
                .error("DB を開けません: \(String(describing: error), privacy: .private)")
            db = try! LocalDatabase.inMemory()
            usesTemporaryDatabase = true
        }
    }

    func api() -> URLSessionKadaiAPI? {
        guard let url = session.serverURL else { return nil }
        let session = self.session
        return URLSessionKadaiAPI(
            baseURL: url, session: transport, tokenProvider: { session.token },
            onUnauthorized: { token in
                Task { @MainActor in AppModel.shared.sessionRejected(token: token) }
            }
        )
    }

    var engine: SyncEngine? {
        lock.lock()
        defer { lock.unlock() }
        guard let url = session.serverURL, let token = session.token else { return nil }
        if let e = cachedEngine, cachedEngineURL == url { return e }
        guard let api = api() else { return nil }
        let db = self.db
        let session = self.session
        let hooks = SyncHooks { [isDemo] list in
            guard !isDemo else { return }
            await NotificationScheduler.reschedule(db: db)
            WidgetStore.setHidden(WidgetStore.hiddenIDs(from: (try? db.pendingMutations()) ?? []))
            // 変わった時だけ描き直す（同期の後は、要約を取り直した時にも描き直すため）
            if WidgetStore.remove(ids: Set(list.filter { $0.status != .pending }.map(\.id))) {
                WidgetCenter.shared.reloadAllTimelines()
            }
            await SpotlightIndex.update(list)
        }
        // ログアウトした後に、実行中だった同期が前の人の内容を書き戻さないようにする
        let e = SyncEngine(api: api, db: db, hooks: hooks, stillValid: { session.token == token })
        cachedEngine = e
        cachedEngineURL = url
        return e
    }

    func resetEngine() {
        lock.lock()
        cachedEngine = nil
        cachedEngineURL = nil
        lock.unlock()
    }
}

/// この端末の通知モード（サーバーの端末設定と同じ値を端末にも持つ）。
enum DeviceSettings {
    static var notifMode: NotifMode {
        get { NotifMode(rawValue: UserDefaults.standard.string(forKey: "notif_mode") ?? "") ?? .hybrid }
        set { UserDefaults.standard.set(newValue.rawValue, forKey: "notif_mode") }
    }

    /// 直近の再計画で端末が通知を受け持つ範囲の終わり（サーバーへ報告する）。
    static var localHorizonAt: Date? {
        get {
            let t = UserDefaults.standard.double(forKey: "local_horizon_at")
            return t > 0 ? Date(timeIntervalSince1970: t) : nil
        }
        set { UserDefaults.standard.set(newValue?.timeIntervalSince1970 ?? 0, forKey: "local_horizon_at") }
    }

    /// APNs が起動ごとに渡す端末トークンはメモリだけに置く。
    @MainActor static var apnsToken: String?

    /// サーバーから APNs で通知が届く状態か（サーバーの返事で決まる）。
    static var serverPush: Bool {
        get { UserDefaults.standard.bool(forKey: "server_push") }
        set { UserDefaults.standard.set(newValue, forKey: "server_push") }
    }
}

/// ローカル通知の再計画。再計画で消すのは、この計算が作った通知（due-・unlock-・digest-）と、
/// 提出済み・ミュートになった課題のスヌーズ。
enum NotificationScheduler {
    /// 組み直しは 1 つずつ。古い一覧で始めた処理が、後から通知を予約し直さないようにする
    private static let queue = SerialRunner()

    static func reschedule(db: LocalDatabase) async {
        await queue.run { await apply(db: db) }
    }

    private static func apply(db: LocalDatabase) async {
        let session = AppServices.shared.session
        // 順番を待っている間に状態が変わりうるので、課題はここで読む
        guard session.isLoggedIn, let me = try? db.me(), let assignments = try? db.assignments() else { return }
        let now = Date()
        let center = UNUserNotificationCenter.current()
        let pending = await center.pendingNotificationRequests().map(\.identifier)
        let limit = LocalNotificationAllocator.budget(pending: pending, assignments: assignments)
        let plan = LocalNotificationAllocator.plan(
            now: now,
            assignments: assignments,
            settings: NotificationSettings(me: me),
            mode: DeviceSettings.notifMode,
            limit: limit,
            serverPush: DeviceSettings.serverPush
        )
        DeviceSettings.localHorizonAt = LocalNotificationAllocator.horizon(
            plan: plan, assignments: assignments, limit: limit, now: now
        )
        let stale = LocalNotificationAllocator.staleIDs(pending: pending, plan: plan, assignments: assignments)
        if !stale.isEmpty { center.removePendingNotificationRequests(withIdentifiers: stale) }
        var allScheduled = true
        for n in plan {
            do { try await center.add(request(for: n, now: now)) } catch { allScheduled = false }
        }
        // 端末で通知が許可されていない・予約に失敗した時は、受け持てる範囲を「なし」にする。
        // 受け持つと伝えてしまうと、サーバーが締切の通知を止め、どこからも届かなくなる
        let status = await center.notificationSettings().authorizationStatus
        if !allScheduled || !(status == .authorized || status == .ephemeral) {
            DeviceSettings.localHorizonAt = nil
        }
        // 予約している間にログアウトした時は残さない
        if !session.isLoggedIn { UNUserNotificationCenterHelper.removeAll() }
    }

    static func request(for n: PlannedNotification, now: Date) -> UNNotificationRequest {
        let content = UNMutableNotificationContent()
        content.title = n.title
        content.body = n.body
        content.sound = .default
        content.interruptionLevel = n.timeSensitive ? .timeSensitive : .active
        content.threadIdentifier = "kadai-reminder"
        if let id = n.assignmentId {
            content.categoryIdentifier = NotificationHandler.reminderCategoryID
            content.userInfo = ["assignment_id": id]
        } else {
            // まとめの通知は、タップで課題の一覧へ
            content.userInfo = ["url": "kadai://home"]
        }
        let interval = max(1, n.fireAt.timeIntervalSince(now))
        let trigger = UNTimeIntervalNotificationTrigger(timeInterval: interval, repeats: false)
        return UNNotificationRequest(identifier: n.id, content: content, trigger: trigger)
    }

    static func requestAuthorization() async {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(
            options: [.alert, .sound, .providesAppNotificationSettings]
        )
    }
}
