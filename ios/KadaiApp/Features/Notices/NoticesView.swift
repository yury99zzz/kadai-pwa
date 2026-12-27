import KadaiCore
import QuickLook
import SwiftUI

/// 大学からのお知らせ。言葉と並びは、新しいデザインにする前の Web 版（NoticesPage.tsx）と同じ。
struct NoticesView: View {
    @EnvironmentObject private var model: AppModel
    @State private var items: [PortalMessage]?
    @State private var details: [Int: PortalMessageDetail] = [:]
    @State private var openId: Int?
    @State private var errorText: String?
    @State private var preview: URL?
    @State private var downloading: String?
    /// この画面を開いて、はじめて見たお知らせ（「新着」の札を付ける）
    @State private var newIds: Set<Int> = []
    /// 日付の列。文字の大きさに合わせて広げる
    @ScaledMetric(relativeTo: .subheadline) private var dateWidth: CGFloat = 48

    private var isAdmin: Bool { model.me?.isAdmin == true }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("大学のポータルに届いたお知らせです（朝7時と夕方17時に取り込みます）。学生全体などに送られたものだけを表示しています。")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
                if let errorText {
                    LoadErrorView(message: errorText) { Task { await load() } }
                }
                if let items {
                    if items.isEmpty {
                        Text("まだお知らせはありません。").font(.subheadline).foregroundStyle(Theme.muted)
                    } else {
                        LazyVStack(alignment: .leading, spacing: 0) {
                            ForEach(items) { m in
                                row(m)
                                Divider()
                            }
                        }
                        .fullCard()
                    }
                } else if errorText == nil {
                    LoadingView()
                }
                Text("元のお知らせは大学のポータルで見られます。").font(.footnote).foregroundStyle(Theme.muted)
            }
            .padding(16)
        }
        .background(Theme.bg)
        .navigationTitle("大学からのお知らせ")
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await load() }
        .task { await load() }
        .quickLookPreview($preview)
    }

    private func row(_ m: PortalMessage) -> some View {
        let isOpen = openId == m.id
        return VStack(alignment: .leading, spacing: 0) {
            Button {
                openId = isOpen ? nil : m.id
                if !isOpen && details[m.id] == nil { Task { await loadDetail(m.id) } }
            } label: {
                HStack(alignment: .top, spacing: 12) {
                    VStack(alignment: .leading, spacing: 1) {
                        if let at = m.receivedAt {
                            let p = JSTFormat.dueParts(at)
                            Text(p.date).font(.subheadline.weight(.bold))
                            Text(p.weekday).font(.caption).foregroundStyle(Theme.muted)
                        }
                    }
                    .monospacedDigit()
                    .frame(width: dateWidth, alignment: .leading)
                    VStack(alignment: .leading, spacing: 2) {
                        if newIds.contains(m.id) { TagLabel("新着", .blue) }
                        // 添付の印は題名の最後の文字に続ける（横に並べると、折り返した題名の途中に見える）
                        titleText(m.title, attached: m.hasAttachments)
                            .font(.subheadline.weight(.semibold))
                            .accessibilityLabel(m.hasAttachments ? "\(m.title)、添付ファイルあり" : m.title)
                        Text(m.sender).font(.footnote).foregroundStyle(Theme.muted)
                        // 端末に残した一覧には表示の設定がないので、取れた時だけ出す
                        if isAdmin && m.visible != nil { Text(adminLine(m)).font(.footnote).foregroundStyle(Theme.muted) }
                    }
                    .multilineTextAlignment(.leading)
                    Spacer(minLength: 0)
                    Image(systemName: isOpen ? "chevron.down" : "chevron.right")
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(Theme.muted)
                }
                .opacity(isAdmin && m.visible == false ? 0.6 : 1)
                .padding(.vertical, 10)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(isOpen ? "開いています" : "閉じています")

            if isOpen { detail(m) }
        }
    }

    @ViewBuilder
    private func detail(_ m: PortalMessage) -> some View {
        if let d = details[m.id] {
            VStack(alignment: .leading, spacing: 10) {
                if d.body.isEmpty {
                    Text(d.detailOk == false ? "本文は取り込んでいません。" : "本文はありません。")
                        .font(.subheadline)
                        .foregroundStyle(Theme.muted)
                } else {
                    Text(LinkText.attributed(d.body)).font(.subheadline).textSelection(.enabled)
                }
                ForEach(d.urls, id: \.self) { u in
                    if let url = LinkText.webURL(u) {
                        Link(u, destination: url).font(.footnote)
                    }
                }
                ForEach(d.attachments, id: \.index) { a in
                    HStack(spacing: 6) {
                        Image(systemName: "paperclip").font(.footnote)
                        if a.available {
                            Button {
                                Task { await open(a, messageId: d.id) }
                            } label: {
                                Text(a.name)
                                    .multilineTextAlignment(.leading)
                                    .frame(minHeight: 44)
                                    .contentShape(Rectangle())
                            }
                            .disabled(downloading != nil)
                        } else {
                            Text("\(a.name)（取り込めませんでした）").foregroundStyle(Theme.muted)
                        }
                        if let size = a.size, size > 0 {
                            Text(ByteCountFormatter.string(fromByteCount: Int64(size), countStyle: .file))
                                .font(.caption)
                                .foregroundStyle(Theme.muted)
                        }
                        if downloading == "\(d.id)-\(a.index)" { ProgressView() }
                    }
                    .font(.subheadline)
                }
                if let until = d.postedTo {
                    let p = JSTFormat.dueParts(until)
                    Text("掲示期間：\(p.date)(\(p.weekday)) \(p.time) まで").font(.footnote).foregroundStyle(Theme.muted)
                }
                if isAdmin {
                    Picker("メンバーへの表示", selection: visibilityBinding(m)) {
                        Text("自動").tag("auto")
                        Text("出す").tag("show")
                        Text("隠す").tag("hide")
                    }
                    .pickerStyle(.segmented)
                }
            }
            .padding(.bottom, 12)
        } else {
            LoadingView()
        }
    }

    private func visibilityBinding(_ m: PortalMessage) -> Binding<String> {
        Binding(
            get: { m.visibility ?? "auto" },
            set: { v in Task { await setVisibility(m.id, v) } }
        )
    }

    private func titleText(_ title: String, attached: Bool) -> Text {
        attached ? Text("\(title) \(Image(systemName: "paperclip"))") : Text(verbatim: title)
    }

    private func adminLine(_ m: PortalMessage) -> String {
        var text = m.visible == true ? "メンバーに表示" : "メンバーには非表示"
        if let n = m.recipientsStudents { text += "（宛先の学生 \(n)人）" }
        if m.detailOk == false { text += "・本文は未取得" }
        return text
    }

    private func load() async {
        // 端末に残っている一覧を先に出す（圏外でも題名は見られる）
        if items == nil, let saved = try? model.services.db.portalMessages(), !saved.isEmpty {
            items = saved
            newIds.formUnion(model.markNoticesSeen(saved.map(\.id)))
        }
        guard let api = model.services.api() else { return }
        do {
            let fresh = try await api.fetchPortalMessages()
            items = fresh
            newIds.formUnion(model.markNoticesSeen(fresh.map(\.id)))
            errorText = nil
        } catch {
            if Task.isCancelled { return }
            let text = model.message(for: error)
            if items != nil, let at = model.lastSyncedAt {
                errorText = "\(text)（\(Freshness.asOf(at, now: Date()))を表示しています）"
            } else {
                errorText = text
            }
        }
    }

    private func loadDetail(_ id: Int) async {
        guard let api = model.services.api() else { return }
        do {
            details[id] = try await api.fetchPortalMessage(id: id)
            errorText = nil
        } catch {
            openId = nil
            errorText = model.message(for: error)
        }
    }

    private func setVisibility(_ id: Int, _ visibility: String) async {
        guard let api = model.services.api() else { return }
        do {
            try await api.setPortalVisibility(messageId: id, visibility: visibility)
            await load()
        } catch {
            errorText = model.message(for: error)
        }
    }

    /// 添付は認証付きで取り、一時フォルダに置いてから iPhone の表示（QuickLook）で開く
    private func open(_ a: PortalAttachment, messageId: Int) async {
        guard let api = model.services.api() else { return }
        downloading = "\(messageId)-\(a.index)"
        defer { downloading = nil }
        do {
            let data = try await api.fetchPortalFile(messageId: messageId, index: a.index)
            let dir = FileManager.default.temporaryDirectory
                .appendingPathComponent("notices/\(messageId)-\(a.index)", isDirectory: true)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let url = dir.appendingPathComponent(a.safeFileName)
            try data.write(to: url, options: .atomic)
            preview = url
        } catch {
            errorText = model.message(for: error)
        }
    }
}

/// 本文の中の URL をリンクにする（それ以外はそのままの文字として出す）
enum LinkText {
    static func attributed(_ text: String) -> AttributedString {
        var out = AttributedString(text)
        guard let detector = try? NSDataDetector(types: NSTextCheckingResult.CheckingType.link.rawValue) else { return out }
        for match in detector.matches(in: text, range: NSRange(text.startIndex..., in: text)) {
            guard let url = match.url, url.scheme == "https" || url.scheme == "http",
                  let range = Range(match.range, in: text),
                  let lower = AttributedString.Index(range.lowerBound, within: out),
                  let upper = AttributedString.Index(range.upperBound, within: out)
            else { continue }
            out[lower..<upper].link = url
        }
        return out
    }

    static func webURL(_ text: String) -> URL? {
        guard let url = URL(string: text), url.scheme == "https" || url.scheme == "http" else { return nil }
        return url
    }
}
