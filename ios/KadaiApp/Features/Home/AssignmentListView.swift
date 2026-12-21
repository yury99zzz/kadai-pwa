import SwiftUI
import KadaiCore

struct AssignmentListView: View {
    @EnvironmentObject private var model: AppModel
    @State private var tab: AssignmentTab = .pending
    @State private var path: [String] = []
    @AppStorage("home.overdueOpen") private var overdueOpen = false
    @AppStorage("home.pastOpen") private var pastOpen = false

    var body: some View {
        NavigationStack(path: $path) {
            let now = Date()
            let sections = AssignmentListBuilder.build(model.assignments, tab: tab, now: now)
            List {
                Section {
                    Picker("表示", selection: $tab) {
                        Text("未提出").tag(AssignmentTab.pending)
                        Text("提出済み").tag(AssignmentTab.done)
                        Text("ミュート").tag(AssignmentTab.muted)
                    }
                    .pickerStyle(.segmented)
                    .listRowBackground(Color.clear)
                    .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 0))
                }

                if let banner = model.banner {
                    Section {
                        Label(banner, systemImage: "wifi.slash")
                            .font(.footnote)
                            .foregroundStyle(Theme.warningAmber)
                    }
                }

                if sections.upcoming.isEmpty && sections.overdue.isEmpty && sections.past.isEmpty {
                    Section {
                        Group {
                            // 一度も取得できていない間は「ありません」と言い切らない
                            if model.lastSyncedAt == nil {
                                ContentUnavailableView(
                                    model.isSyncing ? "課題を取得しています…" : "まだ課題を取得していません",
                                    systemImage: "arrow.triangle.2.circlepath",
                                    description: Text(model.isSyncing ? "" : "下に引っ張ると、もう一度取得します。")
                                )
                            } else {
                                ContentUnavailableView(
                                    tab == .pending ? "未提出の課題はありません" : "課題はありません",
                                    systemImage: "checkmark.circle"
                                )
                            }
                        }
                        .listRowBackground(Color.clear)
                    }
                } else {
                    Section {
                        ForEach(sections.upcoming, id: \.id) { row($0, now: now) }
                    }
                    if !sections.overdue.isEmpty {
                        Section {
                            DisclosureGroup("締切を過ぎた未提出（\(sections.overdue.count)件）", isExpanded: $overdueOpen) {
                                ForEach(sections.overdue, id: \.id) { row($0, now: now) }
                            }
                        }
                    }
                    if !sections.past.isEmpty {
                        Section {
                            DisclosureGroup("\(sections.pastLabel)（\(sections.past.count)件）", isExpanded: $pastOpen) {
                                ForEach(sections.past, id: \.id) { row($0, now: now) }
                            }
                        }
                    }
                }
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .background(Theme.bg)
            .navigationTitle("課題")
            .navigationDestination(for: String.self) { id in
                AssignmentDetailView(assignmentId: id)
            }
            .refreshable { await model.sync(refreshCanvas: true) }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    if model.isSyncing { ProgressView() }
                }
            }
            .sensoryFeedback(.success, trigger: model.feedbackTick)
        }
        .onChange(of: model.openAssignmentId) { _, id in openIfNeeded(id) }
        .onAppear { openIfNeeded(model.openAssignmentId) }
    }

    private func openIfNeeded(_ id: String?) {
        guard let id else { return }
        path = [id]
        model.openAssignmentId = nil
    }

    @ViewBuilder
    private func row(_ a: LocalAssignment, now: Date) -> some View {
        NavigationLink(value: a.id) {
            AssignmentRow(assignment: a, now: now)
        }
        .swipeActions(edge: .leading, allowsFullSwipe: true) {
            Button {
                Task { await model.perform(a.status == .done ? .undone : .done, assignmentId: a.id) }
            } label: {
                Label(a.status == .done ? "未提出に戻す" : "提出済み", systemImage: a.status == .done ? "arrow.uturn.backward" : "checkmark.circle")
            }
            .tint(a.status == .done ? .gray : .green)
        }
        .swipeActions(edge: .trailing) {
            Button {
                Task { await model.perform(a.status == .muted ? .unmute : .mute, assignmentId: a.id) }
            } label: {
                Label(a.status == .muted ? "ミュート解除" : "ミュート", systemImage: a.status == .muted ? "bell" : "bell.slash")
            }
            .tint(.gray)
        }
    }
}

struct AssignmentRow: View {
    let assignment: LocalAssignment
    let now: Date

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            WhenColumn(due: assignment.dueAt, now: now)
            VStack(alignment: .leading, spacing: 4) {
                Text(assignment.title)
                    .font(.body.weight(.semibold))
                    .lineLimit(2)
                Text(assignment.courseName)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                HStack(spacing: 6) {
                    if assignment.quizKind != nil { tag("小テスト", color: Theme.accent) }
                    if assignment.doneSource == "canvas" { tag("Canvasで提出済み", color: .green) }
                    if assignment.mismatch { tag("Canvasでは未提出", color: Theme.warningAmber) }
                    if let s = assignment.scheduledStatus, !s.isEmpty { tag("予約提出", color: Theme.accent) }
                    if let u = assignment.unlockAt, u > now { tag("公開前", color: .secondary) }
                }
            }
        }
        .padding(.vertical, 2)
    }

    private func tag(_ text: String, color: Color) -> some View {
        Text(text)
            .font(.caption2.weight(.semibold))
            .foregroundStyle(color)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(color.opacity(0.12))
            .clipShape(RoundedRectangle(cornerRadius: Theme.tagRadius, style: .continuous))
    }
}
