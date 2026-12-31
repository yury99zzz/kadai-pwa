import Foundation
import os
import UserNotifications
import KadaiCore
import SwiftUI
import UIKit
import WidgetKit

/// 画面が見る状態。データの正本は端末内 DB（LocalDatabase）で、ここはその写し。
enum MaterialsDestination: Hashable, Sendable {
    case syllabus
    case syllabusDetail(year: Int, code: String)
    case viewer(MaterialDocumentRef)
}

/// ログイン画面を出す理由。登録し直すと別のアカウントになるので、一度使った端末ではコードでのログインを先に出す
enum LoginHint: String {
    case expired, loggedOut

    private static let key = "auth.loginHint"

    static var current: LoginHint? {
        get { UserDefaults.standard.string(forKey: key).flatMap(LoginHint.init(rawValue:)) }
        set { UserDefaults.standard.set(newValue?.rawValue, forKey: key) }
    }
}

@MainActor
final class AppModel: ObservableObject {
    static let shared = AppModel()

    let services: AppServices
    private static let log = Logger(subsystem: Bundle.main.bundleIdentifier ?? "kadai", category: "app")

    @Published var assignments: [LocalAssignment] = []
    @Published var courses: [CourseInfo] = []
    /// 日付（「2026-12-22」）ごとの授業と予定。課題の一覧の「今日」に混ぜて出す
    @Published var agendaDays: [String: AgendaDay] = [:]
    var canViewTextbooks: Bool {
        services.isDemo || me?.isAdmin == true || me?.textbookAllowed == true
    }

    @Published var me: MeInfo?
    @Published var loggedIn: Bool
    @Published var canvasLinked = false
    @Published var isSyncing = false
    @Published var banner: String?
    @Published var pendingCount = 0
    @Published var lastSyncedAt: Date?
    /// 通知・URL から来た行き先（RootView が受け取って消す）
    @Published var deepLink: DeepLink?
    /// タブの中の行き先（開く画面が受け取って消す）
    @Published var pendingTarget: RouteTarget?
    /// 受験や入力の画面が開いている間の印。開いている間は、行き先の画面の切り替えを待たせる
    @Published var navigationHolds: Set<UUID> = []
    /// Canvas の連携の直後で、サーバーの初回の取得がまだ終わっていない（一覧で「ありません」と言い切らない）
    @Published var awaitingFirstSync = false {
        didSet {
            if !services.isDemo { UserDefaults.standard.set(awaitingFirstSync, forKey: "canvas.awaitingFirstSync") }
        }
    }
    /// 初回の取得が終わった知らせ（連携の画面は切り替わって消えるので、一覧で出す）
    @Published var linkedNotice = false
    @Published var feedbackTick = 0
    /// 操作が失敗した・断られた時の触覚
    @Published var errorTick = 0
    /// 提出済み以外の操作（ミュート・元に戻す）の軽い触覚
    @Published var impactTick = 0
    /// 課題ごとの「ファイルを提出できるか」（詳細 API の accepts_upload）。起動している間だけ覚える
    @Published var uploadable: [String: Bool] = [:]
    /// Canvas との連携の状態（サーバーの canvas_status。「invalid」はつなぎ直しが必要）
    @Published var canvasStatus = ""
    /// この端末で通知が許可されているか。確かめ終わるまでは nil
    @Published var notificationsAllowed: Bool?
    /// まだ一度も許可を聞いていないか（最初の流れで聞く画面を出す）
    @Published var notificationsUnasked = false
    /// まだ開いていない「大学からのお知らせ」の番号（端末だけで数える）
    @Published var unreadNoticeIds: Set<Int> = []

    private var seenNoticesKey: String { services.isDemo ? "demo.seenIds" : "notices.seenIds" }

    /// 同時に頼まれた同期の合流
    private let syncRunner = CoalescingRunner()
    /// 最後に取り込めた時刻（前面に戻るたびの取り直しを間引く）
    private var lastSyncSucceededAt: Date?

    init(services: AppServices = .shared) {
        self.services = services
        loggedIn = services.session.isLoggedIn
        awaitingFirstSync = !services.isDemo && UserDefaults.standard.bool(forKey: "canvas.awaitingFirstSync")
        reload()
        // 前に消し切れなかった検索の項目を残さない
        if !loggedIn { Task { await SpotlightIndex.clear() } }
    }

    /// 変わった時だけ書く。同じ値でも書くと画面が組み直され、課題の一覧（3 つ）の切り替えが引っかかる
    private func update<V: Equatable>(_ key: ReferenceWritableKeyPath<AppModel, V>, _ value: V) {
        if self[keyPath: key] != value { self[keyPath: key] = value }
    }

    /// 端末内 DB から表示用の状態を読み直す（通信はしない。圏外でも 0.0 秒で出る）。
    func reload() {
        let db = services.db
        // 読み出しに失敗した時は前の値を残す（空にすると「課題はありません」と出てしまう）
        do {
            update(\.assignments, try db.assignments())
            update(\.courses, try db.courses())
            let days = try db.calendarDays().compactMap { AgendaDay(json: $0) }
            update(\.agendaDays, Dictionary(days.map { ($0.date, $0) }, uniquingKeysWith: { _, new in new }))
            update(\.me, try db.me())
            update(\.canvasLinked, (try db.meta("canvas_linked") ?? "0") == "1")
            update(\.canvasStatus, try db.meta("canvas_status") ?? "")
            update(\.pendingCount, try db.pendingMutations().count)
            update(\.lastSyncedAt, try db.lastSyncedAt())
        } catch {
            Self.log.error("端末の読み出しに失敗: \(String(describing: error), privacy: .private)")
        }
        if let messages = try? db.portalMessages() { refreshUnreadNotices(messages.map(\.id)) }
    }

    private var seenNoticeIds: Set<Int>? {
        (UserDefaults.standard.array(forKey: seenNoticesKey) as? [Int]).map { Set($0) }
    }

    private func refreshUnreadNotices(_ ids: [Int]) {
        let seen = seenNoticeIds
        // 初めて受け取った分は「新着」にしない
        if seen == nil && !ids.isEmpty {
            UserDefaults.standard.set(NoticeUnread.merged(seen: nil, adding: ids), forKey: seenNoticesKey)
        }
        update(\.unreadNoticeIds, NoticeUnread.unread(ids: ids, seen: seen))
    }

    /// お知らせの一覧を出した。今回はじめて見た番号を返す
    func markNoticesSeen(_ ids: [Int]) -> Set<Int> {
        guard !ids.isEmpty else { return [] }
        let seen = seenNoticeIds
        let fresh = NoticeUnread.unread(ids: ids, seen: seen)
        UserDefaults.standard.set(NoticeUnread.merged(seen: seen, adding: ids), forKey: seenNoticesKey)
        unreadNoticeIds.subtract(ids)
        return fresh
    }

    func didLogin(token: String, serverURL: URL, me: MeInfo) {
        // 認証切れの後に別の人がログインした時は、前の人の内容と未送信の操作を消す
        if let previous = try? services.db.me(), previous.id != me.id {
            try? services.db.wipeAccountData()
            clearPersonalFiles()
        }
        try? services.session.save(token: token, serverURL: serverURL)
        services.resetEngine()
        lastSyncSucceededAt = nil
        LoginHint.current = nil
        navigationHolds = []
        awaitingFirstSync = false
        linkedNotice = false
        loggedIn = true
        reload()
        // 同期を待たずに、次の画面（Canvas の連携・通知の許可）を決める
        self.me = me
        Task {
            await refreshNotificationStatus()
            await sync()
        }
    }

    /// 認証切れ（401）のときだけログアウトする。通信エラーでは何も消さない。
    func handleUnauthorized() {
        guard loggedIn else { return }
        MaterialDownloader.cancelAll()
        services.session.clearToken()
        services.resetEngine()
        LoginHint.current = .expired
        navigationHolds = []
        resetCanvasRefresh()
        loggedIn = false
        // 使えなくなった端末に、課題名の通知を残さない
        UNUserNotificationCenterHelper.removeAll()
        clearSystemSurfaces()
    }

    /// 通信層が 401 を受けた。今のログインの分だけログアウトする（前のログインの遅れた返事は無視する）
    func sessionRejected(token: String) {
        guard services.session.token == token else { return }
        handleUnauthorized()
    }

    /// ウィジェット・ロック画面・検索に、ログアウトした後の課題が残らないようにする
    private func clearSystemSurfaces() {
        WidgetStore.clear()
        WidgetCenter.shared.reloadAllTimelines()
        Task {
            await DeadlineActivity.endAll()
            await SpotlightIndex.clear()
        }
    }

    /// `deleted` は登録を削除した時（同じアカウントには戻れないので、次は登録の画面を出す）
    func logout(deleted: Bool = false) {
        if services.isDemo { loggedIn = false; return }
        LoginHint.current = deleted ? nil : .loggedOut
        navigationHolds = []
        awaitingFirstSync = false
        linkedNotice = false
        // 次に使う人に、前の人の課題や未送信の操作が残らないようにする
        // 先にトークンを消すと、実行中の同期は消した後に書き戻さない
        services.session.clearToken()
        services.resetEngine()
        try? services.db.wipeAccountData()
        clearPersonalFiles()
        UNUserNotificationCenterHelper.removeAll()
        DeviceSettings.serverPush = false
        DeviceSettings.localHorizonAt = nil
        // 次にログインした時は、課題のタブから始める
        UserDefaults.standard.removeObject(forKey: "home.tab")
        lastSyncSucceededAt = nil
        banner = nil
        resetCanvasRefresh()
        loggedIn = false
        reload()
        clearSystemSurfaces()
    }

    /// 次に使う人に、保存した資料・解答・読んでいたページ・学生番号・開いた添付が残らないようにする。
    /// 認証切れ（同じ人が入り直す）では呼ばない
    private func clearPersonalFiles() {
        TextbookPrefetcher.shared.stop()
        MaterialDownloader.cancelAll()
        for key in UserDefaults.standard.dictionaryRepresentation().keys where key.hasPrefix("lesson.") {
            UserDefaults.standard.removeObject(forKey: key)
        }
        services.materialCache.removeEverything()
        ReadingPositionStore().removeAll()
        StudentNumberStore.shared.save("")
        UserDefaults.standard.removeObject(forKey: seenNoticesKey)
        let fm = FileManager.default
        let temporary = fm.temporaryDirectory
        for name in (try? fm.contentsOfDirectory(atPath: temporary.path)) ?? []
        where name == "notices" || name.hasPrefix("kadai-share-") {
            try? fm.removeItem(at: temporary.appendingPathComponent(name))
        }
    }

    /// ウィジェットの要約を取り直して保存する（確認用のダミーでは、本物の置き場に書かない）
    private func refreshWidgets() async {
        if services.isDemo { return }
        WidgetStore.setHidden(WidgetStore.hiddenIDs(from: (try? services.db.pendingMutations()) ?? []))
        let token = services.session.token
        guard loggedIn, let summary = try? await services.api()?.fetchWidgetSummary(),
              services.session.token == token else { return }
        WidgetStore.save(summary)
        WidgetCenter.shared.reloadAllTimelines()
    }

    /// 同期する。実行中に頼んだ分は捨てずに、終わった後にもう 1 回走らせて待つ
    func sync() async {
        await syncRunner.run(flag: false) { [weak self] _ in
            await self?.runSync()
        }
    }

    /// 連携の状態を受け取るたびに呼び、初回の取得を待っているかを覚える
    func noteCanvasLink(_ info: CanvasLinkInfo) {
        if info.isAwaitingFirstSync { awaitingFirstSync = true }
    }

    /// 初回の取得が終わった後の同期が済んだ
    private func finishFirstSync(_ info: CanvasLinkInfo) {
        guard awaitingFirstSync else { return }
        awaitingFirstSync = false
        linkedNotice = info.linked && info.status == "ok"
    }

    /// 画面が出た時・前面に戻った時の同期。実行中ならそれを待ち、直前に取れていれば何もしない
    func syncIfStale() async {
        if syncRunner.isRunning {
            await syncRunner.join()
            return
        }
        if let at = lastSyncSucceededAt, Date().timeIntervalSince(at) < 30 { return }
        await sync()
    }

    @Published private(set) var submissionRefresh = 0
    private var canvasGate = CanvasRefreshGate()
    private var canvasTask: Task<Void, Never>?
    private var deferredCanvas: Task<Void, Never>?
    private var externalCanvas = false

    private func resetCanvasRefresh() {
        canvasTask?.cancel()
        deferredCanvas?.cancel()
        canvasTask = nil
        deferredCanvas = nil
        externalCanvas = false
        canvasGate = CanvasRefreshGate()
    }

    func noteExternalLink(_ url: URL) {
        guard canvasLinked, let host = url.host?.lowercased() else { return }
        if host.hasSuffix(".instructure.com") || host == "forms.gle"
            || host == "forms.office.com" || host == "forms.microsoft.com"
            || (host == "docs.google.com" && url.path.hasPrefix("/forms"))
            || assignments.contains(where: { $0.formUrls.contains(url.absoluteString)
                || $0.htmlUrl.flatMap({ URL(string: $0)?.host }) == host }) {
            externalCanvas = true
        }
    }

    func returnedToForeground() async {
        let refresh = externalCanvas
        externalCanvas = false
        if refresh && canvasLinked { await refreshAfterAction() }
        await syncIfStale()
    }

    private func scheduleCanvasRefresh(after seconds: TimeInterval, retry: Bool) {
        guard deferredCanvas == nil else { return }
        deferredCanvas = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(seconds)) } catch { return }
            guard let self, !Task.isCancelled else { return }
            self.deferredCanvas = nil
            await self.refreshAfterAction(retry: retry)
        }
    }

    /// 閉じた直後の操作は制限が明けるまで一件だけ残す。手動更新は同期だけでもすぐ行う。
    func refreshAfterAction(manual: Bool = false, retry: Bool = false) async {
        if services.isDemo { await sync(); return }
        guard loggedIn, canvasLinked, let api = services.api() else {
            if manual { await sync() }
            return
        }
        if let canvasTask {
            canvasGate.requestFollowUp()
            await canvasTask.value
            return
        }
        let delay = canvasGate.reserve(at: ProcessInfo.processInfo.systemUptime)
        if delay > 0 {
            if !manual { scheduleCanvasRefresh(after: delay, retry: retry) }
            if manual { await sync() }
            return
        }
        deferredCanvas?.cancel()
        deferredCanvas = nil
        let task = Task { @MainActor in
            defer {
                if !Task.isCancelled {
                    canvasTask = nil
                    if let delay = canvasGate.takeFollowUp(at: ProcessInfo.processInfo.systemUptime) {
                        scheduleCanvasRefresh(after: delay, retry: false)
                    }
                }
            }
            guard !Task.isCancelled else { return }
            let refreshed = try? await api.refreshCanvas()
            guard !Task.isCancelled else { return }
            await sync()
            guard !Task.isCancelled, canvasLinked else { return }
            submissionRefresh += 1
            // 別端末・提出直後など、サーバー側だけ制限中の場合も一度だけ再試行する。
            if refreshed == false && !manual && !retry {
                scheduleCanvasRefresh(after: 60, retry: true)
            }
        }
        canvasTask = task
        await task.value
    }

    private func runSync() async {
        guard let engine = services.engine else { return }
        isSyncing = true
        defer { isSyncing = false }
        // 初回の取得が終わったかは同期の前に見る（後に見ると、終わる前の一覧を「取得済み」にしうる）
        var firstSync: CanvasLinkInfo?
        if awaitingFirstSync, let api = services.api() {
            firstSync = try? await api.fetchCanvasLinkInfo()
        }
        do {
            // 取り込んだらすぐ画面に出す（通知の組み直しなどの後の通信を待たない）
            let outcome = try await engine.sync(onApplied: { @MainActor in self.reload() })
            switch outcome {
            case .synced, .rejected:
                update(\.banner, nil)
                if let firstSync, !firstSync.isAwaitingFirstSync { finishFirstSync(firstSync) }
                lastSyncSucceededAt = Date()
                await reportLocalState()
                await refreshWidgets()
            case .serverPending(let n):
                banner = UserMessage.serverPending(n)
                lastSyncSucceededAt = Date()
                await reportLocalState()
                await refreshWidgets()
            case .pendingRemains(let n):
                banner = UserMessage.offlinePending(n)
            }
            let rejected = await engine.takeRejectedCount()
            if rejected > 0 {
                banner = "\(rejected)件の操作はサーバーに断られました。一覧を確かめてください"
                errorTick += 1
            }
        } catch is CancellationError {
            // 途中でログアウトした。何も書き戻さない
            return
        } catch let e as KadaiAPIError {
            // 読み込みの失敗の詳細は、通信層が端末のログに残している
            if let text = UserMessage.syncFailure(e) {
                banner = text
            } else {
                handleUnauthorized()
            }
        } catch {
            let detail = String(String(describing: error).prefix(500))
            Self.log.error("同期の保存に失敗: \(detail, privacy: .private)")
            banner = "同期に失敗しました（端末に保存できませんでした）"
        }
        reload()
        if !self.services.isDemo { await DeadlineActivity.update(assignments: assignments, startUrgent: DeadlineActivity.auto) }
    }

    /// 端末のローカル通知がどの時点の状態を覆っているかをサーバーへ伝える（hybrid の二重通知防止）。
    /// 溜めた操作が残っている間は、サーバーの状態と食い違うので報告しない。通知モードもここで揃える。
    private func reportLocalState() async {
        guard !services.isDemo else { return }
        guard loggedIn, let api = services.api() else { return }
        var hash: String?
        if (try? services.db.pendingMutations().isEmpty) == true {
            hash = try? services.db.meta("pending_state_hash")
        }
        let horizon = DeviceSettings.localHorizonAt.map { KadaiDate.format($0) }
        // 端末で通知できない時は、締切通知をサーバーに任せる（ハッシュを空で送ると、受け持ちなしになる）
        if horizon == nil { hash = nil }
        // 通知を許可していない端末の宛先は送らない（サーバーが送ったつもりになり、Web の通知も止まるため）
        let status = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
        let allowed = status == .authorized || status == .ephemeral
        let info = try? await api.updateDevice(DeviceUpdate(
            notifMode: DeviceSettings.notifMode,
            appVersion: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
            localStateHash: hash ?? "",
            localHorizonAt: hash == nil ? nil : horizon,
            apnsToken: allowed ? DeviceSettings.apnsToken : ""
        ))
        if let info { DeviceSettings.serverPush = info.apnsActive ?? false }
    }

    /// APNs の端末トークンが届いた。変わった時だけサーバーに知らせる。
    func apnsTokenReceived(_ token: String) async {
        let changed = DeviceSettings.apnsToken != token
        DeviceSettings.apnsToken = token
        if loggedIn, changed || !DeviceSettings.serverPush { await reportLocalState() }
    }

    /// 通知の設定を変える。圏外などで変えられなければ false（端末の表示も元のまま）。
    func updateMe(_ patch: MePatch) async -> Bool {
        guard let api = services.api() else { return false }
        do {
            let fresh = try await api.updateMe(patch)
            guard loggedIn else { return false }
            try? services.db.updateMe(fresh)
            me = fresh
            if services.isDemo {
                if patch.quizAutoSubmit == true { await sync() }
                return true
            }
            // 端末に予約してある締切の通知も、新しい設定で組み直す
            await NotificationScheduler.reschedule(db: services.db)
            await reportLocalState()
            return true
        } catch let e as KadaiAPIError where e == .unauthorized {
            handleUnauthorized()
            return false
        } catch {
            return false
        }
    }

    /// 提出済み・ミュートなどの操作。まず端末内を更新して表示に反映し、可能ならサーバーへ送る。
    func perform(_ action: MutationAction, assignmentId: String) async {
        guard let engine = services.engine else { return }
        var outcome: SyncOutcome?
        let ticksBefore = feedbackTick + impactTick
        do {
            // 通信を待たずに、端末内を書き換えた時点で画面と触覚に反映する
            outcome = try await engine.perform(action, assignmentId: assignmentId) { @MainActor in
                // 行が一覧から抜ける所が分かるように動かす
                withAnimation(Motion.quick) { self.reload() }
                if action == .done { self.feedbackTick += 1 } else { self.impactTick += 1 }
                // 提出済み・ミュートのカウントダウンは、送信や同期を待たずに消す（通知の操作からも同じ）
                if !self.services.isDemo { await DeadlineActivity.update(assignments: self.assignments, startUrgent: false) }
            }
        } catch let e as KadaiAPIError where e == .unauthorized {
            handleUnauthorized()
            return
        } catch {
            errorTick += 1
            banner = feedbackTick + impactTick == ticksBefore
                ? "端末に保存できませんでした。もう一度操作してください"
                : "操作を送れませんでした。あとで自動的に再送します"
        }
        reload()
        switch outcome {
        case .synced?, .rejected?, .serverPending?:
            // 操作の後の状態を取り込んで、サーバーへ端末の状態を伝え直す。
            // 伝えないと、次の同期まで残りの締切通知がサーバーと端末の両方から届く
            await sync()
        case .pendingRemains(let n)?:
            banner = UserMessage.offlinePending(n)
            if !self.services.isDemo { await DeadlineActivity.update(assignments: assignments, startUrgent: false) }
            await refreshWidgets()
        case nil:
            if !self.services.isDemo { await DeadlineActivity.update(assignments: assignments, startUrgent: false) }
            await refreshWidgets()
        }
        if outcome == .rejected {
            banner = "この操作はサーバーに断られました。一覧を確かめてください"
            errorTick += 1
        }
    }

    /// 通知の受け取り方を変えた。端末の予約を組み直して、サーバーにも伝える
    func notificationModeChanged() async {
        guard !services.isDemo else { return }
        await NotificationScheduler.reschedule(db: services.db)
        await reportLocalState()
    }

    func refreshNotificationStatus() async {
        if services.isDemo { notificationsAllowed = true; return }
        let status = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
        notificationsAllowed = status == .authorized || status == .ephemeral || status == .provisional
        notificationsUnasked = status == .notDetermined
        // サーバーからの通知の宛先をもらう（何度呼んでもよい）
        if notificationsAllowed == true, loggedIn { UIApplication.shared.registerForRemoteNotifications() }
        // 前の版で許可した端末にも、iPhone の設定からこのアプリの通知の画面へ行く入口を足す（確認は出ない）
        if status == .authorized { await NotificationScheduler.requestAuthorization() }
    }

    /// 通知を許可する。すでに断っている時は、iPhone の設定を開く（アプリからはもう聞けないため）
    func allowNotifications() async {
        guard !services.isDemo else { return }
        let status = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
        if status == .denied {
            if let url = URL(string: UIApplication.openNotificationSettingsURLString) {
                _ = await UIApplication.shared.open(url)
            }
            return
        }
        await NotificationScheduler.requestAuthorization()
        await refreshNotificationStatus()
        // 許可された分だけ、締切の通知を予約し直してサーバーにも伝える
        await NotificationScheduler.reschedule(db: services.db)
        await reportLocalState()
    }

    /// 画面から直接呼んだ通信の失敗を、画面に出す言葉にする。認証切れならログイン画面へ戻す
    func message(for error: Error) -> String {
        if UserMessage.isUnauthorized(error) { handleUnauthorized() }
        return UserMessage.text(for: error)
    }

    func route(_ link: DeepLink) {
        deepLink = link
    }
}

enum UNUserNotificationCenterHelper {
    static func removeAll() {
        let c = UNUserNotificationCenter.current()
        c.removeAllPendingNotificationRequests()
        c.removeAllDeliveredNotifications()
    }
}
