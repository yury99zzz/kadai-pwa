import SwiftUI
import ActivityKit
import UserNotifications
import WidgetKit
import UIKit
import KadaiCore

struct PrototypeCheckView: View {
    @Binding var lastDeepLink: String
    @Binding var lastNotifAction: String

    @State private var customNote: String = "構造力学Ⅱ 第8回演習"
    @State private var statusMessage: String = "Step I-0 実機プロトタイプ検証画面"
    @State private var activeActivityCount: Int = 0
    @State private var storedSnapshot: WidgetPreviewSnapshot? = SharedStorage.shared.getCompressedCodable(
        WidgetPreviewSnapshot.self,
        forKey: SharedStorage.Keys.widgetSnapshot
    )

    private let storage = SharedStorage.shared

    var body: some View {
        NavigationStack {
            List {
                Section("ステータス") {
                    Text(statusMessage)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    LabeledContent("Bundle ID", value: Bundle.main.bundleIdentifier ?? "不明")
                    LabeledContent("検出 Team ID", value: storage.resolvedTeamPrefix ?? "未検出 (メモリ/標準)")
                    LabeledContent("Keychain Group", value: storage.resolvedAccessGroup ?? "標準グループ")
                    LabeledContent("App Group", value: storage.appGroupContainerURL != nil ? "有効 (併用可)" : "無効 (Keychain共有で動作)")
                }

                Section("① Shared Keychain & Widget 確認") {
                    TextField("ウィジェットに表示するメモ", text: $customNote)
                        .textInputAutocapitalization(.never)

                    Button("Shared Keychain に保存して Widget を更新") {
                        writeSnapshotAndReloadWidget()
                    }
                    .buttonStyle(.borderedProminent)

                    if let snap = storedSnapshot {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("保存済み: \(snap.note)")
                                .font(.footnote.bold())
                            Text("次の授業: \(snap.nextClassText)")
                                .font(.footnote)
                            Text("課題件数: \(snap.items.count)件 (先頭完了=\(snap.items.first?.isDone == true ? "はい" : "いいえ"))")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                    }
                }

                Section("② Live Activity (通信ゼロ秒単位カウントダウン)") {
                    LabeledContent("稼働中の Live Activity", value: "\(activeActivityCount) 件")

                    Button("30分後の締切で Live Activity を開始") {
                        startLiveActivity()
                    }
                    .buttonStyle(.borderedProminent)

                    Button("すべての Live Activity を終了", role: .destructive) {
                        Task { await endAllLiveActivities() }
                    }

                    Text("開始後にロック画面または Dynamic Island を見て、機内モードにしても残り秒数が自動で減り続けることを確認します。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }

                Section("③ kadai:// ディープリンク確認 (Bark 連携用)") {
                    LabeledContent("最終受信 URL", value: lastDeepLink)

                    Button("テスト URL をコピー (Safari 等から開く用)") {
                        UIPasteboard.general.string = "kadai://assignment/assignment:162549"
                        statusMessage = "クリップボードに kadai://assignment/assignment:162549 をコピーしました"
                    }
                }

                Section("④ ローカルインタラクティブ通知確認") {
                    LabeledContent("最終通知アクション", value: lastNotifAction)

                    Button("通知を許可して5秒後にテスト通知を発火") {
                        scheduleInteractiveTestNotification()
                    }

                    Text("ボタンを押したらすぐホーム画面に戻るかロックし、届いた通知を長押しして「提出済みにする」ボタンが出るか確認します。")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            .navigationTitle("課題 iOS Step I-0")
            .onAppear {
                refreshActivityCount()
                if storedSnapshot == nil {
                    writeSnapshotAndReloadWidget()
                }
            }
        }
    }

    private func writeSnapshotAndReloadWidget() {
        var snap = WidgetPreviewSnapshot.sample(now: Date())
        snap.note = customNote
        do {
            try storage.setCompressedCodable(snap, forKey: SharedStorage.Keys.widgetSnapshot)
            storedSnapshot = storage.getCompressedCodable(
                WidgetPreviewSnapshot.self,
                forKey: SharedStorage.Keys.widgetSnapshot
            )
            WidgetCenter.shared.reloadAllTimelines()
            statusMessage = "Shared Keychain 保存＆Widget タイムライン更新を要求しました"
        } catch {
            statusMessage = "Keychain 保存エラー: \(error.localizedDescription)"
        }
    }

    private func startLiveActivity() {
        guard ActivityAuthorizationInfo().areActivitiesEnabled else {
            statusMessage = "設定で Live Activity が無効になっています"
            return
        }
        let now = Date()
        let attributes = DeadlineActivityAttributes(
            assignmentId: "assignment:162549",
            title: customNote.isEmpty ? "第０８回授業内演習" : customNote,
            courseName: "構造力学及び演習Ⅱ",
            dueAt: now.addingTimeInterval(30 * 60)
        )
        let state = DeadlineActivityAttributes.ContentState(
            statusText: "未提出・通信ゼロカウントダウン中",
            isCompleted: false
        )
        do {
            let content = ActivityContent(state: state, staleDate: attributes.dueAt)
            _ = try Activity.request(attributes: attributes, content: content, pushType: nil)
            refreshActivityCount()
            statusMessage = "Live Activity を開始しました（ロック画面 / Dynamic Island を確認してください）"
        } catch {
            statusMessage = "Live Activity 開始失敗: \(error.localizedDescription)"
        }
    }

    private func endAllLiveActivities() async {
        let finalState = DeadlineActivityAttributes.ContentState(statusText: "提出済み", isCompleted: true)
        let content = ActivityContent(state: finalState, staleDate: nil)
        for activity in Activity<DeadlineActivityAttributes>.activities {
            await activity.end(content, dismissalPolicy: .immediate)
        }
        await MainActor.run {
            refreshActivityCount()
            statusMessage = "すべての Live Activity を終了しました"
        }
    }

    private func refreshActivityCount() {
        activeActivityCount = Activity<DeadlineActivityAttributes>.activities.count
    }

    private func scheduleInteractiveTestNotification() {
        let center = UNUserNotificationCenter.current()
        center.requestAuthorization(options: [.alert, .sound, .badge]) { granted, error in
            if let error {
                Task { @MainActor in
                    statusMessage = "通知権限エラー: \(error.localizedDescription)"
                }
                return
            }
            guard granted else {
                Task { @MainActor in
                    statusMessage = "通知が許可されていません（設定アプリで確認してください）"
                }
                return
            }
            let content = UNMutableNotificationContent()
            content.title = "締切3時間前: 構造力学及び演習Ⅱ"
            content.body = "\(customNote)（長押しで「提出済みにする」を押せます）"
            content.sound = .default
            content.categoryIdentifier = NotificationHandler.reminderCategoryID
            if #available(iOS 15.0, *) {
                content.interruptionLevel = .timeSensitive
            }

            let trigger = UNTimeIntervalNotificationTrigger(timeInterval: 5, repeats: false)
            let req = UNNotificationRequest(
                identifier: "proto-test-\(UUID().uuidString)",
                content: content,
                trigger: trigger
            )
            center.add(req) { addErr in
                Task { @MainActor in
                    if let addErr {
                        statusMessage = "通知予約失敗: \(addErr.localizedDescription)"
                    } else {
                        statusMessage = "5秒後に通知が鳴ります。今すぐホーム画面へ戻って長押しを試してください"
                    }
                }
            }
        }
    }
}
