import SwiftUI
import KadaiCore
import UIKit

/// Bark（通知アプリ）との連携。サーバーの URL を Bark に登録 → 発行された URL を貼り付け → 暗号鍵を Bark に設定 → テスト通知。
struct BarkPairingView: View {
    @EnvironmentObject private var model: AppModel
    @State private var barkInstalled = false
    @State private var serverURL = ""
    @State private var pasted = ""
    @State private var paired = false
    @State private var busy = false
    @State private var message: String?
    @State private var copied: String?

    private let appStoreURL = URL(string: "https://apps.apple.com/jp/app/bark-customed-notifications/id1403753865")!

    var body: some View {
        Form {
            Section {
                if barkInstalled {
                    Label("Bark が入っています", systemImage: "checkmark.circle.fill").foregroundStyle(.green)
                } else {
                    Label("Bark が見つかりません", systemImage: "exclamationmark.triangle.fill").foregroundStyle(Theme.warningAmber)
                    Link("App Store で Bark を入れる", destination: appStoreURL)
                }
            } header: {
                Text("① Bark を入れる")
            } footer: {
                Text("Bark は iPhone へ届く通知を暗号化したまま受け取るアプリです。圏外でなければ、課題の通知は Bark から届きます。")
            }

            Section {
                if !serverURL.isEmpty {
                    Text(serverURL).font(.system(.footnote, design: .monospaced)).textSelection(.enabled)
                }
                Button("サーバーのアドレスをコピーして Bark を開く") {
                    UIPasteboard.general.string = serverURL
                    if let u = URL(string: "bark://") { UIApplication.shared.open(u) }
                }
                .disabled(serverURL.isEmpty)
            } header: {
                Text("② Bark にサーバーを登録")
            } footer: {
                Text("Bark の右上の「＋」→ サーバーの追加で、コピーしたアドレスを貼り付けます。登録すると Bark に「https://…/bark/（キー）/」の URL が出るのでコピーします。")
            }

            Section {
                TextField("コピーした URL かキー", text: $pasted)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                Button("クリップボードから貼り付け") {
                    if let s = UIPasteboard.general.string { pasted = s }
                }
                Button {
                    Task { await pair() }
                } label: {
                    if busy { ProgressView() } else { Text("ペアリングする").bold() }
                }
                .disabled(busy || BarkPairing.parseDeviceKey(from: pasted) == nil)
            } header: {
                Text("③ ペアリング")
            }

            if paired {
                Section {
                    let key = DeviceSettings.barkCipherKey
                    row("アルゴリズム", "AES256")
                    row("モード", "CBC")
                    row("パディング", "pkcs7")
                    row("キー", key)
                    Button(copied == key ? "コピーしました" : "キーをコピー") {
                        UIPasteboard.general.string = key
                        copied = key
                    }
                } header: {
                    Text("④ Bark に暗号化を設定")
                } footer: {
                    Text("Bark で、この端末のデバイス設定（暗号化）を上の値にします。キーは次に開いた時にもここから見られます。")
                }

                Section {
                    Button("暗号化テスト通知を送る") { Task { await testPush() } }
                } header: {
                    Text("⑤ テスト")
                } footer: {
                    Text("Bark に通知が届き、タップするとこのアプリの設定に戻ってくれば成功です。")
                }
            }

            if let message {
                Section { Text(message).font(.footnote) }
            }
        }
        .navigationTitle("Bark の連携")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
        .onChange(of: model.deepLink) { _, link in
            if case .settings(let ok)? = link, ok { message = "テスト通知から戻りました。連携は成功です 🎉" }
        }
    }

    private func row(_ title: String, _ value: String) -> some View {
        HStack {
            Text(title)
            Spacer()
            Text(value).font(.system(.footnote, design: .monospaced)).textSelection(.enabled)
        }
    }

    private func load() async {
        if let u = URL(string: "bark://") { barkInstalled = UIApplication.shared.canOpenURL(u) }
        guard let api = model.services.api() else { return }
        if let info = try? await api.fetchDevice() {
            serverURL = info.barkServerUrl
            paired = info.hasBarkKeys
        } else if let base = model.services.session.serverURL {
            serverURL = base.absoluteString + "/bark"
        }
    }

    private func pair() async {
        guard let api = model.services.api(), let key = BarkPairing.parseDeviceKey(from: pasted) else { return }
        busy = true
        message = nil
        defer { busy = false }
        do {
            let info = try await api.updateDevice(DeviceUpdate(
                deviceName: "iPhone",
                notifMode: DeviceSettings.notifMode,
                muteWebPush: true,
                barkDeviceKey: key,
                barkCipherKey: DeviceSettings.barkCipherKey,
                barkEnabled: true
            ))
            paired = info.hasBarkKeys
            message = "ペアリングしました。次に暗号化の設定をしてテスト通知を送ってください"
        } catch let e as KadaiAPIError {
            message = (e == .network) ? "接続できませんでした" : "ペアリングに失敗しました（キーの形式やサーバーの設定を確認してください）"
        } catch {
            message = "ペアリングに失敗しました"
        }
    }

    private func testPush() async {
        guard let api = model.services.api() else { return }
        do {
            try await api.sendTestPush()
            message = "テスト通知を送りました。Bark に届くか確認してください"
        } catch {
            message = "テスト通知を送れませんでした。Bark の暗号化設定とキーを確認してください"
        }
    }
}
