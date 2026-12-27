import KadaiCore
import SwiftUI

/// 1問の表示と入力。回答の形は Web 版と同じ（QuizAnswers）。
struct QuizQuestionView: View {
    let question: QuizQuestion
    let value: JSONValue?
    let canvasBase: URL
    let readOnly: Bool
    let update: (JSONValue) -> Void
    let openInCanvas: () -> Void

    private var current: JSONValue { value ?? QuizAnswers.defaultValue(question) }
    /// 説明文だけの欄は問題ではないので、番号を付けない
    private var heading: String { question.slug == QuizSlug.noInteraction ? "説明" : "問\(question.number)" }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(heading).font(.headline)
                if let points = question.points {
                    Text("\(QuizScore.text(points))点").font(.footnote).foregroundStyle(Theme.muted)
                }
                if question.required { TagLabel("必須") }
            }
            if let body = question.stimulusBody, !body.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    if let title = question.stimulusTitle, !title.isEmpty { Text(title).font(.subheadline.weight(.bold)) }
                    html(body)
                }
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Theme.bg)
                .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))
            }
            content
        }
        .fullCard()
        .disabled(readOnly)
    }

    private func html(_ text: String, interactive: Bool = true) -> some View {
        QuizHTML(html: text, canvasBase: canvasBase, interactive: interactive)
    }

    /// 問題文。穴埋めの空欄の印は「［空欄1］」にして、入力欄は下にまとめる
    private var stem: String {
        var text = question.body
        for (i, blank) in question.blanks.enumerated() {
            let pattern = "<span\\b[^>]*\\bid=[\"']blank_\(NSRegularExpression.escapedPattern(for: blank.id))[\"'][^>]*>\\s*</span>"
            text = text.replacingOccurrences(of: pattern, with: "［空欄\(i + 1)］", options: [.regularExpression, .caseInsensitive])
        }
        return text
    }

    private func option<L: View>(_ selected: Bool, multiple: Bool, action: @escaping () -> Void, @ViewBuilder label: () -> L) -> some View {
        Button(action: action) {
            HStack(spacing: 10) {
                Image(systemName: multiple ? (selected ? "checkmark.square.fill" : "square") : (selected ? "largecircle.fill.circle" : "circle"))
                    .font(.title3)
                    .foregroundStyle(selected ? Theme.accent : Theme.muted)
                label().frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(10)
            .contentShape(Rectangle())
            .background(selected ? Theme.accentSoft : Color.clear)
            .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius).stroke(selected ? Theme.accent : Theme.line))
            .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    /// `spoken` は、同じ名前の欄が並ぶ時に読み上げで区別するための言葉
    private func menu(
        _ label: String, spoken: String? = nil, selection: String, options: [(String, String)],
        set: @escaping (String) -> Void
    ) -> some View {
        // Picker の menu 表示は、狭い幅で言葉が途中から折り返すので、幅いっぱいのボタンにする
        let chosen = options.first { $0.0 == selection }?.1
        return Menu {
            Picker(label, selection: Binding(get: { selection }, set: set)) {
                Text("選択してください").tag("")
                ForEach(Array(options.enumerated()), id: \.offset) { Text($0.element.1).tag($0.element.0) }
            }
        } label: {
            HStack(spacing: 8) {
                Text(chosen ?? "選択してください")
                    .multilineTextAlignment(.leading)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Image(systemName: "chevron.up.chevron.down").font(.footnote)
            }
            .padding(10)
            .contentShape(Rectangle())
            .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius).stroke(Theme.fieldBorder))
        }
        .accessibilityLabel("\(spoken ?? label)：\(chosen ?? "未選択")")
    }

    private func plain(_ html: String) -> String { HTMLText.plain(html) }

    @ViewBuilder
    private var content: some View {
        switch question.slug {
        case QuizSlug.choice:
            html(stem)
            ForEach(question.choices) { c in
                option(current.stringValue == c.id, multiple: false, action: { update(.string(c.id)) }) {
                    html(c.body, interactive: false)
                }
            }
        case QuizSlug.multiAnswer:
            html(stem)
            Text("当てはまるものをすべて選んでください").font(.footnote).foregroundStyle(Theme.muted)
            ForEach(question.choices) { c in
                option(QuizAnswers.strings(current).contains(c.id), multiple: true, action: { update(QuizAnswers.toggleMulti(current, c.id)) }) {
                    html(c.body, interactive: false)
                }
            }
        case QuizSlug.trueFalse:
            html(stem)
            ForEach([true, false], id: \.self) { v in
                option(current.boolValue == v, multiple: false, action: { update(.bool(v)) }) {
                    Text(v ? question.trueLabel : question.falseLabel)
                }
            }
        case QuizSlug.ordering:
            ordering
        case QuizSlug.matching:
            html(stem)
            ForEach(Array(question.matchingQuestions.enumerated()), id: \.element.id) { i, q in
                VStack(alignment: .leading, spacing: 4) {
                    html(q.body, interactive: false)
                    menu("組み合わせ\(i + 1)", spoken: "組み合わせ\(i + 1)、\(plain(q.body))",
                         selection: QuizAnswers.matchValue(current, q.id),
                         options: question.matchingAnswers.map { ($0, plain($0)) },
                         set: { update(QuizAnswers.setMatch(current, q.id, $0)) })
                }
            }
        case QuizSlug.categorization:
            html(stem)
            Text("それぞれの項目を、当てはまるカテゴリに分けてください").font(.footnote).foregroundStyle(Theme.muted)
            ForEach(question.distractors) { d in
                VStack(alignment: .leading, spacing: 4) {
                    html(d.body, interactive: false)
                    menu("カテゴリ", spoken: "\(plain(d.body))のカテゴリ", selection: QuizAnswers.categoryOf(current, d.id),
                         options: question.categoryOrder.map { ($0, plain(question.categoryName($0))) },
                         set: { update(QuizAnswers.setCategory(current, order: question.categoryOrder, item: d.id, to: $0.isEmpty ? nil : $0)) })
                }
            }
        case QuizSlug.fillBlank, QuizSlug.richFillBlank:
            html(stem)
            ForEach(Array(question.blanks.enumerated()), id: \.element.id) { i, blank in
                blankControl(i, blank)
            }
        case QuizSlug.numeric, QuizSlug.formula:
            html(stem)
            TextField("答え", text: Binding(get: { current.stringValue ?? "" }, set: { update(.string($0)) }))
                .keyboardType(.numbersAndPunctuation)
                .autocorrectionDisabled()
                .textInputAutocapitalization(.never)
                .textFieldStyle(.roundedBorder)
                .accessibilityLabel("\(heading)の答え")
        case QuizSlug.essay:
            html(stem)
            QuizEssayInput(html: current.stringValue ?? "", label: "\(heading)の答え") { update(.string($0)) }
        case QuizSlug.hotSpot:
            html(stem)
            hotSpot
        case QuizSlug.noInteraction:
            html(stem)
        default:
            html(stem)
            Text("この形式（\(question.typeName.isEmpty ? "不明" : question.typeName)）は、アプリではまだ答えられません。Canvasの画面で答えてください。")
                .font(.footnote.weight(.semibold))
            Button("Canvasで開く", action: openInCanvas).buttonStyle(.kadaiSecondary)
        }
    }

    @ViewBuilder
    private func blankControl(_ index: Int, _ blank: QuizBlank) -> some View {
        let selected = QuizAnswers.blankValue(current, blank.id)
        HStack(spacing: 8) {
            Text("空欄\(index + 1)").font(.subheadline).foregroundStyle(Theme.muted)
            if blank.answerType == "openEntry" {
                TextField("入力", text: Binding(get: { selected }, set: { update(QuizAnswers.setBlank(current, blank.id, $0)) }))
                    .autocorrectionDisabled()
                    .textInputAutocapitalization(.never)
                    .textFieldStyle(.roundedBorder)
                    .accessibilityLabel("空欄\(index + 1)")
            } else {
                let choices = blank.choices.isEmpty ? question.wordBank : blank.choices
                menu("空欄\(index + 1)", selection: selected, options: choices.map { ($0.id, plain($0.body)) },
                     set: { update(QuizAnswers.setBlank(current, blank.id, $0)) })
            }
        }
    }

    @ViewBuilder
    private var ordering: some View {
        let all = question.choices
        let ids = (value == nil ? all.map(\.id) : QuizAnswers.strings(current)).filter { id in all.contains { $0.id == id } }
        html(stem)
        Text("上下のボタンで正しい順に並べ替えてください").font(.footnote).foregroundStyle(Theme.muted)
        ForEach(Array(ids.enumerated()), id: \.element) { i, id in
            HStack(spacing: 8) {
                Text("\(i + 1)").font(.footnote.weight(.bold)).foregroundStyle(Theme.muted)
                html(all.first { $0.id == id }?.body ?? "", interactive: false)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Button { update(.array(QuizAnswers.move(ids, i, -1).map { .string($0) })) } label: { Image(systemName: "arrow.up") }
                    .buttonStyle(.kadaiSecondary)
                    .disabled(i == 0)
                    .accessibilityLabel("\(i + 1)番目を上へ")
                Button { update(.array(QuizAnswers.move(ids, i, 1).map { .string($0) })) } label: { Image(systemName: "arrow.down") }
                    .buttonStyle(.kadaiSecondary)
                    .disabled(i == ids.count - 1)
                    .accessibilityLabel("\(i + 1)番目を下へ")
            }
        }
        if value == nil {
            // 最初の並びが正しいこともある。動かさなくても答えられるようにする
            Button("この並びで回答する") { update(.array(ids.map { .string($0) })) }
                .buttonStyle(.kadaiSecondary)
        }
    }

    @ViewBuilder
    private var hotSpot: some View {
        let points = QuizAnswers.hotspotPoints(value)
        if let url = question.imageURL.flatMap({ QuizImage.url($0, canvasBase: canvasBase) }) {
            AsyncImage(url: url) { phase in
                if let image = phase.image {
                    image.resizable().scaledToFit()
                        .overlay {
                            GeometryReader { geo in
                                ZStack(alignment: .topLeading) {
                                    Color.clear.contentShape(Rectangle())
                                        .onTapGesture { p in
                                            guard geo.size.width > 0, geo.size.height > 0 else { return }
                                            let point = QuizAnswers.Point(x: p.x / geo.size.width, y: p.y / geo.size.height)
                                            update(QuizAnswers.addPoint(value, point, count: question.hotspotsCount))
                                        }
                                    ForEach(Array(points.enumerated()), id: \.offset) { _, p in
                                        Circle()
                                            .fill(Theme.dangerRed)
                                            .frame(width: 14, height: 14)
                                            .position(x: p.x * geo.size.width, y: p.y * geo.size.height)
                                            .allowsHitTesting(false)
                                    }
                                }
                            }
                        }
                } else if phase.error != nil {
                    Text("回答用の画像を表示できません。Canvasの画面で答えてください。").font(.footnote.weight(.semibold))
                } else {
                    ProgressView().frame(maxWidth: .infinity)
                }
            }
        } else {
            Text("回答用の画像を表示できません。Canvasの画面で答えてください。").font(.footnote.weight(.semibold))
        }
        HStack {
            Button("選択をやり直す") { update(.object([:])) }
                .buttonStyle(.kadaiSecondary)
                .controlSize(.small)
                .disabled(points.isEmpty)
            Text(points.isEmpty ? "画像をタップして位置を選んでください" : "\(points.count)か所を選択中")
                .font(.footnote)
                .foregroundStyle(Theme.muted)
        }
    }
}

/// 記述・短答の入力欄。回答は HTML で持ち、欄には文字に戻して出す。
/// 打っている間は文字をそのまま持つ（HTML から戻すと末尾の空白などが変わるため）。
private struct QuizEssayInput: View {
    let html: String
    let label: String
    let commit: (String) -> Void
    @State private var text = ""
    @State private var seen: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            TextEditor(text: $text)
                .frame(minHeight: 120)
                .padding(4)
                .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius).stroke(Theme.fieldBorder))
                .accessibilityLabel(label)
            if QuizAnswers.hasFormatting(html) {
                Text("Canvasで付けた太字・画像などは、ここには出ません。書き直すと消えます。")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
        }
        .onAppear { sync() }
        .onChange(of: html) { _, _ in sync() }
        .onChange(of: text) { _, new in
            guard seen != nil else { return }
            let next = QuizAnswers.textToHTML(new)
            // 欄に出し直しただけの時は、回答を書き換えない
            if next == seen || new == QuizAnswers.htmlToText(seen ?? "") { return }
            seen = next
            commit(next)
        }
    }

    private func sync() {
        if seen == html { return }
        seen = html
        text = QuizAnswers.htmlToText(html)
    }
}
