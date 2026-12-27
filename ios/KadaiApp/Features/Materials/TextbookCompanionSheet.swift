import KadaiCore
import SwiftUI

/// 『理工系学生のための基礎英語Ⅰ』の紙面ページ番号（/PageLabels）に連動する単語・解答ハーフモーダル。
struct TextbookCompanionSheet: View {
    let currentPageLabel: String?
    let answers: [String: [String: [String]]]
    @Binding var drawerHeight: CompanionDrawerHeight
    /// 画面の高さ。引き出しの段の高さを決める
    let maxHeight: CGFloat
    let onJumpToPageLabel: (String) -> Void

    @StateObject private var speech = EnglishSpeechPlayer()
    /// 指で引いている量（下向きが正）
    @State private var dragOffset: Double = 0
    @GestureState private var isDragging = false

    /// たたむ・中くらい・最大の順
    private static let stops: [CompanionDrawerHeight] = [.collapsed, .medium, .expanded]

    private var stopHeights: [Double] {
        let total = Double(maxHeight)
        return [64, min(360, max(240, total * 0.42)), max(320, total * 0.78)]
    }

    private var baseHeight: Double {
        stopHeights[Self.stops.firstIndex(of: drawerHeight) ?? 0]
    }

    private var currentHeight: Double {
        DrawerSnap.height(base: baseHeight, translation: dragOffset, in: stopHeights)
    }

    /// 指の動きに付いて高さを変え、離した位置と速さに近い段へ落ち着く
    private var drag: some Gesture {
        // 引くと見出しも動くので、画面の座標で測る
        DragGesture(minimumDistance: 10, coordinateSpace: .global)
            .updating($isDragging) { _, state, _ in state = true }
            .onChanged { value in dragOffset = Double(value.translation.height) }
            .onEnded { value in
                let projected = baseHeight - Double(value.predictedEndTranslation.height)
                let index = DrawerSnap.nearestIndex(to: projected, in: stopHeights)
                withAnimation(Motion.quick) {
                    drawerHeight = Self.stops[index]
                    dragOffset = 0
                }
            }
    }

    private var sortedLabels: [String] {
        TextbookAnswerHelper.sortedPageLabels(answers.keys)
    }

    private var currentSections: [String: [String]]? {
        guard let currentPageLabel else { return nil }
        return answers[currentPageLabel]
    }

    private var sectionTitles: [String] {
        guard let currentSections else { return [] }
        return currentSections.keys.sorted { a, b in
            if a == TextbookAnswerHelper.vocabSectionLabel { return true }
            if b == TextbookAnswerHelper.vocabSectionLabel { return false }
            return a.localizedStandardCompare(b) == .orderedAscending
        }
    }

    private var currentItemCount: Int {
        currentSections?.values.reduce(0) { $0 + $1.count } ?? 0
    }

    private var isCollapsed: Bool {
        drawerHeight == .collapsed
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 28, style: .continuous)
        return content
            .frame(maxWidth: .infinity)
            .frame(height: CGFloat(currentHeight), alignment: .top)
            .clipShape(shape)
            // 外側は iOS 26 のシートと同じガラス。開いた中身は、読めるように不透明の面にする
            .glassEffect(.regular, in: shape)
            .padding(.horizontal, 8)
            .padding(.bottom, 4)
            // 引いている途中で取り消された時も、元の段へ戻す
            .onChange(of: isDragging) { _, dragging in
                if !dragging && dragOffset != 0 {
                    withAnimation(Motion.quick) { dragOffset = 0 }
                }
            }
            .onDisappear {
                speech.stop()
            }
    }

    private var content: some View {
        VStack(spacing: 0) {
            VStack(spacing: 0) {
                Capsule()
                    .fill(Color.secondary.opacity(0.4))
                    .frame(width: 36, height: 5)
                    .padding(.top, 7)
                    .padding(.bottom, 2)
                headerBar
            }
            .contentShape(Rectangle())
            .gesture(drag)
            // たたんだ状態から引き上げている間も、中身を見せる
            if !isCollapsed || dragOffset != 0 {
                Divider()
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        pageChipBar

                        if !sectionTitles.isEmpty, let sections = currentSections {
                            ForEach(sectionTitles, id: \.self) { title in
                                sectionCard(title: title, lines: sections[title] ?? [])
                            }
                        } else {
                            emptyPageGuide
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.vertical, 12)
                }
                .background(Color(.systemGroupedBackground))
            }
        }
    }

    private var headerBar: some View {
        HStack(spacing: 10) {
            Image(systemName: "text.book.closed")
                .foregroundStyle(Theme.accent)
            VStack(alignment: .leading, spacing: 1) {
                HStack(spacing: 6) {
                    Text(currentPageLabel.map { "紙面 p.\($0)" } ?? "単語・解答")
                        .font(.subheadline.weight(.semibold))
                        .monospacedDigit()
                    if currentItemCount > 0 {
                        let hasVocab = sectionTitles.contains(TextbookAnswerHelper.vocabSectionLabel)
                        Text(hasVocab ? "単語 \(currentItemCount)語" : "解答 \(currentItemCount)件")
                            .font(.caption.weight(.medium))
                            .padding(.horizontal, 7)
                            .padding(.vertical, 2)
                            .background(Theme.accent.opacity(0.14))
                            .foregroundStyle(Theme.accent)
                            .clipShape(Capsule())
                    } else {
                        Text("このページに単語・解答はありません")
                            .font(.caption)
                            .foregroundStyle(Theme.muted)
                    }
                }
            }
            Spacer()
            // ドラッグを使えなくても、最大まで広げられるようにする
            if !isCollapsed {
                expandButton
            }
            Button {
                withAnimation(Motion.quick) {
                    drawerHeight = isCollapsed ? .medium : .collapsed
                }
            } label: {
                Image(systemName: isCollapsed ? "chevron.up.circle.fill" : "chevron.down.circle")
                    .font(.title3)
                    .foregroundStyle(Theme.accent)
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel(isCollapsed ? "単語・解答を開く" : "単語・解答を折りたたむ")
        }
        .padding(.horizontal, 16)
        .frame(height: 50)
        .contentShape(Rectangle())
        .onTapGesture {
            if isCollapsed {
                withAnimation(Motion.quick) {
                    drawerHeight = .medium
                }
            }
        }
    }

    private var expandButton: some View {
        let isExpanded = drawerHeight == .expanded
        return Button {
            withAnimation(Motion.quick) {
                drawerHeight = isExpanded ? .medium : .expanded
            }
        } label: {
            Image(systemName: isExpanded ? "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right")
                .foregroundStyle(Theme.accent)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .accessibilityLabel(isExpanded ? "単語・解答を小さくする" : "単語・解答を大きくする")
    }

    private var pageChipBar: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                ForEach(sortedLabels, id: \.self) { label in
                    let isSelected = label == currentPageLabel
                    Button {
                        onJumpToPageLabel(label)
                    } label: {
                        Text("p.\(label)")
                            .font(.caption.monospacedDigit().weight(isSelected ? .bold : .regular))
                            .padding(.horizontal, 10)
                            .padding(.vertical, 5)
                            .background(isSelected ? Theme.accent : Color(.secondarySystemGroupedBackground))
                            .foregroundStyle(isSelected ? Theme.onAccent : Color.primary)
                            .clipShape(Capsule())
                            .overlay(
                                Capsule()
                                    .stroke(isSelected ? Theme.accent : Theme.line, lineWidth: 1)
                            )
                            .frame(minWidth: 44, minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(isSelected ? .isSelected : [])
                }
            }
        }
    }

    @ViewBuilder
    private func sectionCard(title: String, lines: [String]) -> some View {
        let isVocab = title == TextbookAnswerHelper.vocabSectionLabel
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .font(.caption.weight(.bold))
                .foregroundStyle(Theme.muted)

            VStack(spacing: 0) {
                ForEach(Array(lines.enumerated()), id: \.offset) { idx, line in
                    if idx > 0 { Divider().padding(.leading, 12) }
                    let speakText = TextbookAnswerHelper.speechText(for: line, isVocab: isVocab)
                    let itemId = "\(currentPageLabel ?? "")-\(title)-\(idx)"
                    let isSpeaking = speech.speakingId == itemId

                    HStack(alignment: .top, spacing: 10) {
                        if isVocab {
                            let parsed = TextbookAnswerHelper.parseVocabLine(line)
                            VStack(alignment: .leading, spacing: 2) {
                                HStack(spacing: 6) {
                                    Text(parsed.english)
                                        .font(.subheadline.weight(.semibold))
                                        .textSelection(.enabled)
                                    if let katakana = parsed.katakana, !katakana.isEmpty {
                                        Text("[\(katakana)]")
                                            .font(.caption)
                                            .foregroundStyle(Theme.muted)
                                    }
                                }
                                if !parsed.rest.isEmpty {
                                    Text(parsed.rest)
                                        .font(.footnote)
                                        .foregroundStyle(.primary)
                                        .textSelection(.enabled)
                                }
                            }
                        } else {
                            HStack(alignment: .top, spacing: 6) {
                                Text("\(idx + 1).")
                                    .font(.caption.monospacedDigit())
                                    .foregroundStyle(Theme.muted)
                                    .frame(width: 20, alignment: .trailing)
                                Text(line)
                                    .font(.footnote)
                                    .textSelection(.enabled)
                            }
                        }

                        Spacer(minLength: 4)

                        if let speakText {
                            Button {
                                speech.toggle(id: itemId, text: speakText)
                            } label: {
                                Image(systemName: isSpeaking ? "speaker.wave.2.fill" : "speaker.wave.2")
                                    .font(.body)
                                    .foregroundStyle(isSpeaking ? Theme.accent : Theme.muted)
                                    .frame(width: 44, height: 44)
                                    .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel("\(speakText) を発音")
                        }
                    }
                    .padding(.horizontal, 12)
                    .padding(.vertical, 9)
                }
            }
            .background(Color(.secondarySystemGroupedBackground))
            .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))
        }
    }

    private var emptyPageGuide: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("表示中のページに対応する単語・解答はありません。")
                .font(.subheadline)
                .foregroundStyle(Theme.muted)
            Text("上の「p.60」「p.61」などのチップをタップすると、該当ページへ直接移動します。")
                .font(.caption)
                .foregroundStyle(Theme.muted)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(.secondarySystemGroupedBackground))
        .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))
    }
}
