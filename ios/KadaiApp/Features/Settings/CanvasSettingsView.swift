import KadaiCore
import SwiftUI
import UIKit

/// 設定「Canvas連携」。預かるのはアクセストークンだけで、画面にも二度と出さない。
/// 言葉は、新しいデザインにする前の Web 版（CanvasLinkCard.tsx）と同じ。
/// 並びは「手順と発行ボタン → 預かるもの → 貼り付け欄」（発行のページを開く前に手順が読めるように）。
struct CanvasSettingsView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openURL) private var openURL
    @State private var link: CanvasLinkInfo?
    @State private var token = ""
    @State private var busy = false
    @State private var errorText: String?
    /// 失敗の文は、押したボタンの近くに出す
    @State private var errorPlace = ErrorPlace.top
    @State private var notice: String?
    @State private var copiedAddress = false
    @State private var asksDisconnect = false
    @State private var attempt = 0

    private enum ErrorPlace { case top, linked, token }

    private var trimmedToken: String { token.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        List {
            if model.me?.canvasRequired == true {
                Section {
                    Text("このアプリは、あなたの Canvas の受講コースと課題を使います。連携すると使えるようになります（学科は問いません）。")
                        .font(.subheadline)
                }
                .kadaiRow()
            }
            if let errorText, errorPlace == .top {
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
        .onChange(of: token) { _, _ in
            if errorPlace == .token { errorText = nil }
        }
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
            linkedSections(link)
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
                stepsSection(link)
                promisesSection
                tokenSection
            }
        }
    }

    @ViewBuilder
    private func linkedSections(_ link: CanvasLinkInfo) -> some View {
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
        } footer: {
            if let errorText, errorPlace == .linked {
                Text(errorText).foregroundStyle(Theme.dangerRed)
            }
        }
        .kadaiRow()
    }

    private func stepsSection(_ link: CanvasLinkInfo) -> some View {
        Section {
            Text("連携すると、Canvasで提出した課題が自動で「提出済み」になります。").font(.subheadline)
            ForEach(Array(Self.steps.enumerated()), id: \.offset) { i, line in
                Text("\(i + 1). \(line)").font(.footnote)
            }
            if let text = link.tokenPageUrl, let url = URL(string: text) {
                Button("Canvasでトークンを発行する") { openURL(url) }
                Button("アドレスをコピー") {
                    UIPasteboard.general.url = url
                    copiedAddress = true
                    AccessibilityNotification.Announcement("Canvasのアドレスをコピーしました").post()
                }
                if copiedAddress {
                    Text("Canvasのアドレスをコピーしました。プライベートタブに貼り付けて開いてください。").font(.footnote)
                }
            }
            DisclosureGroup("ログインで「403」「app_not_configured_for_user」と出る時") {
                Text("大学のものではないGoogleアカウント（個人のGmailなど）でログインしようとしているのが原因です。Googleのアカウント選択で大学のアカウントを選び直すか、「アドレスをコピー」を押してプライベートタブで開き、大学のアカウントだけでログインしてください。")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
            .font(.footnote)
        }
        .kadaiRow()
    }

    /// 同意に関わる文は見えたままにし、しくみの説明は畳む
    private var promisesSection: some View {
        Section {
            ForEach(Self.promises, id: \.self) { line in promiseLine(line) }
            DisclosureGroup("何が保存されるか") {
                ForEach(Self.details, id: \.self) { line in promiseLine(line) }
            }
            .font(.footnote)
        } header: {
            SectionTitle("預かるもの")
        }
        .kadaiRow()
    }

    private func promiseLine(_ line: String) -> some View {
        Text("・\(line)").font(.footnote).foregroundStyle(Theme.muted)
    }

    private var tokenSection: some View {
        Section {
            if model.services.isDemo {
                Text("見本のトークンで連携を試せます。実際のトークンは不要です。")
                Button("見本を入力") { token = "demo-token-for-local-preview" }
            }
            SecureField("ここに貼り付け", text: $token)
                .disabled(model.services.isDemo)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            Button(busy ? "確認中…" : "連携する") { Task { await connect() } }
                .disabled(busy || trimmedToken.count < 20)
        } header: {
            SectionTitle("アクセストークン")
        } footer: {
            tokenFooter
        }
        .kadaiRow()
    }

    @ViewBuilder
    private var tokenFooter: some View {
        if let errorText, errorPlace == .token {
            Text(errorText).foregroundStyle(Theme.dangerRed)
        } else if !token.isEmpty && trimmedToken.count < 20 {
            Text("短すぎます。トークン全体を貼り付けてください。")
        }
    }

    private static let promises = [
        "預かるのはCanvasの「アクセストークン」だけです。大学のIDやパスワードは使いません。",
        "小テストの回答と得点の掲載や、正答の再利用は任意です。メニューの「小テスト」で変更できます。",
        "運用者は管理画面で、連携した人のCanvas上の名前・学籍番号・ログインID・メールアドレスを確認できます。",
        "いつでもこの画面から解除でき、解除するとすぐに削除されます。",
    ]

    private static let details = [
        "使うのは、課題と提出状況・採点やコメントの取得、授業資料の取り出し、あなたがこのアプリから行う提出（予約提出を含む）です。",
        "トークンは暗号化して保存し、トークン自体は運用者の画面にも表示しません。",
    ]

    private static let steps = [
        "下の「Canvasでトークンを発行する」で開いたページの「新しいアクセストークン」を押す",
        "目的に「Strokely」と入れ、有効期限をできるだけ先（最長30日。切れる前にこのアプリが自動で延ばします）にして「トークンを生成」を押す",
        "表示されたトークンをコピーして、このアプリに戻って下に貼り付ける",
    ]

    private func fail(_ error: Error, at place: ErrorPlace) {
        let text = model.message(for: error)
        errorText = text
        errorPlace = place
        AccessibilityNotification.Announcement(text).post()
    }

    private func load() async {
        guard let api = model.services.api() else { return }
        errorText = nil
        do {
            link = try await api.fetchCanvasLinkInfo()
            await waitForFirstSync()
        } catch {
            if Task.isCancelled { return }
            fail(error, at: .top)
        }
    }

    /// 連携直後は初回の取得が裏で走るので、終わるまで数秒ごとに状態を見る
    private func waitForFirstSync() async {
        guard let api = model.services.api() else { return }
        for _ in 0..<40 {
            guard link?.isAwaitingFirstSync == true else { return }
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
            let linked = try await api.linkCanvas(token: trimmedToken)
            link = linked
            // 途中でアプリを離れても、一覧が「ありません」と言い切らないように覚えておく
            model.noteCanvasLink(linked)
            token = ""
            // 初回の取得が終わってから同期する（連携前の画面は、同期すると切り替わる）
            await waitForFirstSync()
            await model.sync()
        } catch {
            fail(error, at: .token)
        }
    }

    private func setAutoExtend(_ on: Bool) async {
        guard let api = model.services.api() else { return }
        busy = true
        errorText = nil
        defer { busy = false }
        do {
            link = try await api.setCanvasAutoExtend(on)
        } catch {
            fail(error, at: .linked)
        }
    }

    private func disconnect() async {
        guard let api = model.services.api() else { return }
        busy = true
        errorText = nil
        defer { busy = false }
        do {
            try await api.unlinkCanvas()
            model.awaitingFirstSync = false
            model.linkedNotice = false
            link = try await api.fetchCanvasLinkInfo()
            notice = "連携を解除し、トークンを削除しました。念のため、Canvasの設定ページでもこのトークンを削除してください。"
            await model.sync()
        } catch {
            fail(error, at: .linked)
        }
    }
}
