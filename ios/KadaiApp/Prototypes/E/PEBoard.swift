#if DEBUG
import SwiftUI

/// 発車標：「次にどこへ行くか」と「何を、いつまでに」
struct PEBoard: View {
    let model: PEModel
    let space: Namespace.ID

    private struct Place {
        let room: String
        let when: String
        let what: String
        let changed: Bool
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let place = nextPlace() {
                placeView(place)
            }
            Divider().overlay(PEColor.ground.opacity(0.4))
            if let next = model.store.next {
                deadline(next)
            } else {
                Text("これからの締切はありません").font(.headline)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .foregroundStyle(PEColor.ground)
        .background(PEColor.ink, in: RoundedRectangle(cornerRadius: 24, style: .continuous))
    }

    private func nextPlace() -> Place? {
        let store = model.store
        for day in 0..<model.span {
            let date = store.day(day)
            for lesson in store.lessons(on: date) where !lesson.cancelled {
                guard let end = model.clock(lesson.end, day: day), end > store.now else { continue }
                let when = store.relativeDay(date) + " " + lesson.start
                let what = "\(lesson.period)限 " + store.course(lesson.courseID).short
                return Place(room: lesson.room, when: when, what: what, changed: lesson.roomChanged)
            }
        }
        return nil
    }

    private func placeView(_ place: Place) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("次に向かう　" + place.when)
                .font(.caption.weight(.bold))
            Text(place.room)
                .font(.system(.title, design: .rounded).weight(.heavy))
            HStack(spacing: 8) {
                Text(place.what).font(.subheadline)
                if place.changed {
                    Label("教室変更", systemImage: "arrow.triangle.swap")
                        .font(.caption.weight(.heavy))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .overlay(Capsule().strokeBorder(lineWidth: 1.5))
                }
            }
        }
        .accessibilityElement(children: .combine)
    }

    private func deadline(_ task: ProtoTask) -> some View {
        Button {
            model.open(task.id, key: "board-" + task.id)
        } label: {
            HStack(spacing: 10) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("次の締切　" + model.store.remainingText(task))
                        .font(.headline.weight(.heavy))
                    Text(task.title)
                        .font(.subheadline)
                        .multilineTextAlignment(.leading)
                }
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.headline)
            }
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(PEPressStyle())
        .background {
            if model.openKey != "board-" + task.id {
                RoundedRectangle(cornerRadius: 12)
                    .fill(Color.clear)
                    .modifier(PEMatched(id: "board-" + task.id, space: space, enabled: !model.reduceMotion))
            }
        }
    }
}

/// 未提出・提出済み・ミュートの切り替え
struct PEFilterBar: View {
    let model: PEModel
    @Namespace var knob

    var body: some View {
        HStack(spacing: 4) {
            ForEach(ProtoFilter.allCases) { filter in
                button(filter)
            }
        }
        .padding(4)
        .background(PEColor.surface, in: Capsule())
    }

    private func button(_ filter: ProtoFilter) -> some View {
        let on = model.filter == filter
        let count = model.store.tasks(filter).count
        return Button {
            model.setFilter(filter)
        } label: {
            Text(filter.label + " \(count)")
                .font(.subheadline.weight(on ? .heavy : .medium))
                .foregroundStyle(on ? PEColor.onStrong : PEColor.ink)
                .lineLimit(1)
                .minimumScaleFactor(0.7)
                .frame(maxWidth: .infinity, minHeight: 44)
                .background {
                    if on {
                        Capsule().fill(PEColor.free)
                            .matchedGeometryEffect(id: "knob", in: knob)
                    }
                }
                .contentShape(Capsule())
        }
        .buttonStyle(PEPressStyle())
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}
#endif
