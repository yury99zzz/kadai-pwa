import KadaiCore
import SwiftUI
import UIKit

/// 設定「Canvas連携」。預かるのはアクセストークンだけで、画面にも二度と出さない。
/// 言葉は、新しいデザインにする前の Web 版（CanvasLinkCard.tsx）と同じ。
struct CanvasSettingsView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openURL) private var openURL
    @State private var link: CanvasLinkInfo?
    @State private var token = ""
    @State private var busy = false
    @State private var errorText: String?
    @State private var notice: String?
    @State private var asksDisconnect = false
    @State private var attempt = 0

    var body: some View {
        List {
            if model.me?.canvasRequired == true {
                Section {
                    Text("このアプリは、あなたの Canvas の受講コースと課題を使います。連携すると使えるようになります（学科は問いません）。")
                        .font(.subheadline)
                }
                .kadaiRow()
            }
            if let errorText {
                Section { Text(errorText).font(.footnote).foregroundStyle(Theme.dangerRed) }.kadaiRow()
            }
            if let notice {
                Section { Text(notice).font(.footnote) }.kadaiRow()
            }
            if let link {
                if !link.available {
                    Section { Text("このサーバーでは、Canvas との連携は使えません。").foregroundStyle(Theme.muted) }.kadaiRow()
                } else {
                    content(link)
                }
            } else if errorText == nil {
                Section { LoadingView() }.kadaiRow()
            } else {
                Section { Button("もう一度") { attempt += 1 } }.kadaiRow()
            }
        }
        .kadaiList()
        .navigationTitle("Canvas連携")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: attempt) { await load() }
        .alert("Canvasとの連携を解除します", isPresented: $asksDisconnect) {
            Button("解除する", role: .destructive) { Task { await disconnect() } }
            Button("やめる", role: .cancel) {}
        } message: {
            Text(link?.adminToken == true
                ? "預かっているトークンはすぐに削除されます。"
                : "預かっているトークンはすぐに削除されます。もう一度連携するまで、課題や授業の画面は使えなくなります。")
        }
    }

    @ViewBuilder
    private func content(_ link: CanvasLinkInfo) -> some View {
        if link.linked && link.status == "ok" {
            Section {
                HStack(spacing: 8) {
                    TagLabel("連携中", .blue)
                    if !link.initialSynced {
                        Text("Canvasから取得中…（数十秒かかることがあります）").font(.footnote).foregroundStyle(Theme.muted)
                    } else if let at = link.lastSyncAt {
                        Text("最終取得：\(JSTFormat.full(at))").font(.footnote).foregroundStyle(Theme.muted)
                    }
                }
                if let note = link.expiryNote(now: Date()) {
                    Text(note.text).font(.footnote).foregroundStyle(note.isError ? Theme.dangerRed : Theme.muted)
                }
                Toggle(isOn: Binding(get: { link.autoExtend }, set: { on in Task { await setAutoExtend(on) } })) {
                    VStack(alignment: .leading) {
                        Text("期限を自動で延ばす")
                        Text("期限が近づくと、最長30日先まで延ばします。").font(.footnote).foregroundStyle(Theme.muted)
                    }
                }
                .disabled(busy)
                if let at = link.lastExtendedAt {
                    Text("最後に延ばした日：\(JSTFormat.full(at))").font(.footnote).foregroundStyle(Theme.muted)
                }
            } footer: {
                Text("Canvasで提出した課題は、自動で「提出済み」になり、締切のお知らせが止まります。")
            }
            .kadaiRow()

            Section {
                Button("連携を解除する", role: .destructive) { asksDisconnect = true }.disabled(busy)
            }
            .kadaiRow()
        }

        if link.status == "invalid" {
            Section {
                Text("Canvasとの連携が切れています（トークンの期限切れか、Canvas側で削除された可能性があります）。もう一度トークンを発行して貼り付けてください。")
                    .font(.footnote)
                    .foregroundStyle(Theme.dangerRed)
            }
            .kadaiRow()
        }

        if !link.linked || link.status == "invalid" {
            if link.adminToken == true {
                Section {
                    Text("運用者は .env のCanvasトークンで、提出済みの自動判定やアプリからの提出ができます。連携は不要です。")
                        .font(.footnote)
                }
                .kadaiRow()
            } else {
                form(link)
            }
        }
    }

    @ViewBuilder
    private func form(_ link: CanvasLinkInfo) -> some View {
        Section {
            Text("連携すると、Canvasで提出した課題が自動で「提出済み」になります。").font(.subheadline)
            ForEach(Self.promises, id: \.self) { line in
                Text("・\(line)").font(.footnote).foregroundStyle(Theme.muted)
            }
        }
        .kadaiRow()

        Section {
            if let text = link.tokenPageUrl, let url = URL(string: text) {
                Button("Canvasでトークンを発行する") { openURL(url) }
                Button("アドレスをコピー") {
                    UIPasteboard.general.url = url
                    notice = "Canvasのアドレスをコピーしました。プライベートタブに貼り付けて開いてください。"
                }
            }
            ForEach(Array(Self.steps.enumerated()), id: \.offset) { i, line in
                Text("\(i + 1). \(line)").font(.footnote)
            }
            DisclosureGroup("ログインで「403」「app_not_configured_for_user」と出る時") {
                Text("大学のものではないGoogleアカウント（個人のGmailなど）でログインしようとしているのが原因です。Googleのアカウント選択で大学のアカウントを選び直すか、「アドレスをコピー」を押してプライベートタブで開き、大学のアカウントだけでログインしてください。")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
            .font(.footnote)
        }
        .kadaiRow()

        Section {
            SecureField("ここに貼り付け", text: $token)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            Button(busy ? "確認中…" : "連携する") { Task { await connect() } }
                .disabled(busy || token.trimmingCharacters(in: .whitespacesAndNewlines).count < 20)
        } header: {
            SectionTitle("アクセストークン")
        }
        .kadaiRow()
    }

    private static let promises = [
        "預かるのはCanvasの「アクセストークン」だけです。大学のIDやパスワードは使いません。",
        "使うのは、課題と提出状況・採点やコメントの取得、授業資料の取り出し、あなたがこのアプリから行う提出（予約提出を含む）です。",
        "小テストの自分の回答と得点も保存します。「みんなの回答」が使える時は、同じコースの連携した人に表示名つきで見えます（Web 版の小テストの設定でオフにできます）。",
        "運用者は管理画面で、連携した人のCanvas上の名前・学籍番号・ログインID・メールアドレスを確認できます。",
        "トークンは暗号化して保存し、トークン自体は運用者の画面にも表示しません。",
        "いつでもこの画面から解除でき、解除するとすぐに削除されます。",
    ]

    private static let steps = [
        "開いたページの「新しいアクセストークン」を押す",
        "目的に「課題リマインダー」と入れ、有効期限をできるだけ先（最長30日。切れる前にこのアプリが自動で延ばします）にして「トークンを生成」を押す",
        "表示されたトークンをコピーして、このアプリに戻って下に貼り付ける",
    ]

    private func load() async {
        guard let api = model.services.api() else { return }
        errorText = nil
        do {
            link = try await api.fetchCanvasLinkInfo()
            await waitForFirstSync()
        } catch {
            if Task.isCancelled { return }
            errorText = model.message(for: error)
        }
    }

    /// 連携直後は初回の取得が裏で走るので、終わるまで数秒ごとに状態を見る
    private func waitForFirstSync() async {
        guard let api = model.services.api() else { return }
        for _ in 0..<40 {
            guard let l = link, l.linked, l.status == "ok", !l.initialSynced else { return }
            try? await Task.sleep(for: .seconds(3))
            if Task.isCancelled { return }
            guard let next = try? await api.fetchCanvasLinkInfo() else { continue }
            link = next
            if next.initialSynced {
                notice = "連携しました。Canvasで提出した課題は自動で「提出済み」になります。受講しているコースの課題が出ます。"
                await model.sync()
            }
        }
    }

    private func connect() async {
        guard let api = model.services.api() else { return }
        busy = true
        errorText = nil
        notice = nil
        defer { busy = false }
        do {
            link = try await api.linkCanvas(token: token.trimmingCharacters(in: .whitespacesAndNewlines))
            token = ""
            // 初回の取得が終わってから同期する（連携前の画面は、同期すると切り替わる）
            await waitForFirstSync()
            await model.sync()
        } catch {
            errorText = model.message(for: error)
        }
    }

    private func setAutoExtend(_ on: Bool) async {
        guard let api = model.services.api() else { return }
        busy = true
        defer { busy = false }
        do {
            link = try await api.setCanvasAutoExtend(on)
        } catch {
            errorText = model.message(for: error)
        }
    }

    private func disconnect() async {
        guard let api = model.services.api() else { return }
        busy = true
        errorText = nil
        defer { busy = false }
        do {
            try await api.unlinkCanvas()
            link = try await api.fetchCanvasLinkInfo()
            notice = "連携を解除し、トークンを削除しました。念のため、Canvasの設定ページでもこのトークンを削除してください。"
            await model.sync()
        } catch {
            errorText = model.message(for: error)
        }
    }
}
