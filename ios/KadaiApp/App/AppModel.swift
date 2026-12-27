import Foundation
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

@MainActor
final class AppModel: ObservableObject {
    static let shared = AppModel()

    let services = AppServices.shared

    @Published var assignments: [LocalAssignment] = []
    @Published var courses: [CourseInfo] = []
    /// 日付（「2026-12-22」）ごとの授業と予定。課題の一覧の「今日」に混ぜて出す
    @Published var agendaDays: [String: AgendaDay] = [:]
    @Published var me: MeInfo?
    @Published var loggedIn: Bool
    @Published var canvasLinked = false
    @Published var isSyncing = false
    @Published var banner: String?
    @Published var pendingCount = 0
    @Published var lastSyncedAt: Date?
    /// 通知・Bark・URL から来た行き先（RootView が受け取って消す）
    @Published var deepLink: DeepLink?
    /// 課題一覧が受け取って詳細を開く
    @Published var openAssignmentId: String?
    /// 授業タブが受け取ってコース選択やシラバスへ遷移する
    @Published var openMaterialsDestination: MaterialsDestination?
    /// メニュータブが受け取って設定の画面へ遷移する
    @Published var openMenuDestination: MenuDestination?
    @Published var feedbackTick = 0
    /// 課題ごとの「ファイルを提出できるか」（詳細 API の accepts_upload）。起動している間だけ覚える
    @Published var uploadable: [String: Bool] = [:]
    /// Canvas との連携の状態（サーバーの canvas_status。「invalid」はつなぎ直しが必要）
    @Published var canvasStatus = ""
    /// この端末で通知が許可されているか。確かめ終わるまでは nil
    @Published var notificationsAllowed: Bool?
    /// まだ一度も許可を聞いていないか（最初の流れで聞く画面を出す）
    @Published var notificationsUnasked = false
    /// カレンダータブが受け取って、指された日や時間割を開く
    @Published var openCalendar: CalendarTarget?
    /// kadai://settings?paired=1（Bark のテスト通知のタップ）で戻ってきた回数
    @Published var barkPairedTick = 0

    private init() {
        loggedIn = AppServices.shared.session.isLoggedIn
        reload()
    }

    /// 端末内 DB から表示用の状態を読み直す（通信はしない。圏外でも 0.0 秒で出る）。
    func reload() {
        let db = services.db
        assignments = (try? db.assignments()) ?? []
        courses = (try? db.courses()) ?? []
        let days = ((try? db.calendarDays()) ?? []).compactMap { AgendaDay(json: $0) }
        agendaDays = Dictionary(days.map { ($0.date, $0) }, uniquingKeysWith: { _, new in new })
        me = try? db.me()
        canvasLinked = ((try? db.meta("canvas_linked")) ?? "0") == "1"
        canvasStatus = (try? db.meta("canvas_status")) ?? ""
        pendingCount = (try? db.pendingMutations().count) ?? 0
        lastSyncedAt = try? db.lastSyncedAt()
    }

    func didLogin(token: String, serverURL: URL, me: MeInfo) {
        try? services.session.save(token: token, serverURL: serverURL)
        services.resetEngine()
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
        services.session.clearToken()
        services.resetEngine()
        loggedIn = false
        clearSystemSurfaces()
    }

    /// ウィジェットとロック画面に、ログアウトした後の課題が残らないようにする
    private func clearSystemSurfaces() {
        WidgetStore.clear()
        WidgetCenter.shared.reloadAllTimelines()
        Task { await DeadlineActivity.endAll() }
    }

    func logout() {
        // 次に使う人に、前の人の課題や未送信の操作が残らないようにする
        try? services.db.wipeAccountData()
        services.session.clearToken()
        services.resetEngine()
        UNUserNotificationCenterHelper.removeAll()
        loggedIn = false
        reload()
        clearSystemSurfaces()
    }

    /// ウィジェットの要約を取り直して保存する（確認用のダミーでは、本物の置き場に書かない）
    private func refreshWidgets() async {
        #if DEBUG
        if DemoMode.isOn { return }
        #endif
        guard loggedIn, let summary = try? await services.api()?.fetchWidgetSummary() else { return }
        WidgetStore.save(summary)
        WidgetCenter.shared.reloadAllTimelines()
    }

    func sync(refreshCanvas: Bool = false) async {
        guard let engine = services.engine, !isSyncing else { return }
        isSyncing = true
        defer { isSyncing = false }
        if refreshCanvas, canvasLinked, let api = services.api() {
            // 連携済みの時だけ Canvas から取り直す。サーバー側の制限（2 分）などで失敗しても同期は続ける
            _ = try? await api.refreshCanvas()
        }
        do {
            let outcome = try await engine.sync()
            switch outcome {
            case .synced:
                banner = nil
                await reportLocalState()
                await refreshWidgets()
            case .pendingRemains(let n): banner = "オフラインのため、\(n)件の操作はまだ送れていません"
            }
        } catch let e as KadaiAPIError {
            switch e {
            case .unauthorized: handleUnauthorized()
            case .network: banner = "オフラインです（最後に取得した内容を表示しています）"
            case .decoding:
                banner = "同期に失敗しました（読み込み）: " + String(KadaiAPIError.lastDecodingDetail.prefix(500))
            case .http(let code): banner = "同期に失敗しました（サーバー \(code)）"
            }
        } catch {
            banner = "同期に失敗しました（保存）: " + String(String(describing: error).prefix(500))
        }
        reload()
        await DeadlineActivity.update(assignments: assignments, startUrgent: DeadlineActivity.auto)
    }

    /// 端末のローカル通知がどの時点の状態を覆っているかをサーバーへ伝える（hybrid の二重通知防止）。
    /// 溜めた操作が残っている間は、サーバーの状態と食い違うので報告しない。通知モードもここで揃える。
    private func reportLocalState() async {
        guard let api = services.api() else { return }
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
            try? services.db.updateMe(fresh)
            me = fresh
            // 端末に予約してある締切の通知も、新しい設定で組み直す
            await NotificationScheduler.reschedule(assignments: assignments, db: services.db)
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
        do {
            // 通信を待たずに、端末内を書き換えた時点で画面と触覚に反映する
            let outcome = try await engine.perform(action, assignmentId: assignmentId) { @MainActor in
                self.reload()
                self.feedbackTick += 1
            }
            if case .pendingRemains(let n) = outcome { banner = "オフラインのため、\(n)件の操作はまだ送れていません" } else { banner = nil }
        } catch let e as KadaiAPIError where e == .unauthorized {
            handleUnauthorized()
        } catch {
            banner = "操作を送れませんでした。あとで自動的に再送します"
        }
        reload()
        // Canvas で未提出かどうかはサーバーが判定する。取り込んで、確認の通知を端末に予約する
        if action == .done { await sync() }
        await DeadlineActivity.update(assignments: assignments, startUrgent: false)
        // 「元に戻す」で戻った課題も、ウィジェットに出し直す
        await refreshWidgets()
    }

    func refreshNotificationStatus() async {
        let status = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
        notificationsAllowed = status == .authorized || status == .ephemeral || status == .provisional
        notificationsUnasked = status == .notDetermined
        // サーバーからの通知の宛先をもらう（何度呼んでもよい）
        if notificationsAllowed, loggedIn { UIApplication.shared.registerForRemoteNotifications() }
    }

    /// 通知を許可する。すでに断っている時は、iPhone の設定を開く（アプリからはもう聞けないため）
    func allowNotifications() async {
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
        await NotificationScheduler.reschedule(assignments: assignments, db: services.db)
        await reportLocalState()
    }

    /// 画面から直接呼んだ通信の失敗を、画面に出す言葉にする。認証切れならログイン画面へ戻す
    func message(for error: Error) -> String {
        if let e = error as? ServerMessage { return e.text }
        switch error as? KadaiAPIError {
        case .unauthorized?:
            handleUnauthorized()
            return "ログインし直してください"
        case .network?: return "通信できませんでした。電波の良い所で、もう一度試してください"
        case .http(let code)?: return "できませんでした（サーバー \(code)）"
        case .decoding?: return "読み込めませんでした。アプリの更新が必要かもしれません"
        case nil: return "できませんでした"
        }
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
