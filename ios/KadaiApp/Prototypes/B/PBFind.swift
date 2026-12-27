#if DEBUG
import SwiftUI

/// 一覧を引き下げる（または虫めがね）と出る「探す」
struct PBFindView: View {
    let store: ProtoStore
    let model: PBModel

    @State private var query = ""
    @FocusState private var focused: Bool

    init(store: ProtoStore, model: PBModel) {
        self.store = store
        self.model = model
    }

    private var results: [ProtoTask] {
        let all = store.tasks.filter { !$0.isPastTerm }
        if query.isEmpty { return Array(all.prefix(4)) }
        return all.filter { task in
            task.title.localizedStandardContains(query)
                || store.course(task.courseID).name.localizedStandardContains(query)
        }
    }

    var body: some View {
        ZStack(alignment: .top) {
            PBTheme.paper.ignoresSafeArea()
            VStack(alignment: .leading, spacing: 0) {
                field
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(results) { task in
                            row(task)
                        }
                        if results.isEmpty {
                            Text("見つかりません")
                                .font(.subheadline)
                                .foregroundStyle(PBTheme.ink3)
                                .padding(.vertical, 24)
                        }
                    }
                }
                .scrollDismissesKeyboard(.immediately)
            }
            .padding(.horizontal, PBTheme.margin)
        }
        .onAppear { focused = true }
        .accessibilityAddTraits(.isModal)
        .accessibilityAction(.escape) { close() }
    }

    private var field: some View {
        HStack(spacing: 8) {
            TextField("課題や科目を探す", text: $query)
                .font(.title2.weight(.light))
                .focused($focused)
                .submitLabel(.search)
                .frame(minHeight: 52)
            Button {
                close()
            } label: {
                Image(systemName: "xmark")
                    .font(.headline)
                    .foregroundStyle(PBTheme.ink)
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(PBPressStyle(radius: 22))
            .accessibilityLabel("閉じる")
        }
        .overlay(alignment: .bottom) { PBTheme.ai.frame(height: 1.5) }
        .padding(.vertical, 8)
    }

    private func row(_ task: ProtoTask) -> some View {
        Button {
            close()
            model.open(task.id, source: "list-\(task.id)")
        } label: {
            HStack(alignment: .top, spacing: 12) {
                PBGlyph(kind: store.pbGlyph(task, completing: false), pressure: store.pbPie(task))
                VStack(alignment: .leading, spacing: 3) {
                    Text(task.title)
                        .font(.body)
                        .foregroundStyle(PBTheme.ink)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Text("\(store.course(task.courseID).short)・\(store.date(task.due))")
                        .font(.caption)
                        .foregroundStyle(PBTheme.ink3)
                }
                Spacer(minLength: 0)
            }
            .padding(.vertical, 12)
            .contentShape(Rectangle())
            .overlay(alignment: .bottom) { PBTheme.hair.frame(height: 0.5) }
        }
        .buttonStyle(PBPressStyle())
    }

    private func close() {
        focused = false
        withAnimation(model.spring) { model.finding = false }
    }
}
#endif
