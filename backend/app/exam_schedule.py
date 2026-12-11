"""シラバスの試験の回を、その授業のコマ（日付と時限）に当てる（カレンダーの「シラバスからの目安」）。

授業のコマを、学期（Q、または前学期・後学期）の授業日に沿って日付順・時限順に並べ、第 k 回を k 番目のコマとする。
1回が何コマかは、コマの数とシラバスの回の数から決める（14回で14コマなら1コマ、7回で14コマなら2コマ）。
週2日の授業（月・木など）は日付順に交互に、2限続きの授業はその日の前の時限から数える。
2026年度のシラバスに書かれた実施日と比べて確かめた（docs/spec.md「シラバスからの目安」）。

シラバスに実施日が書いてあり、それがその授業のある日なら、その日を使う（回の順と日付の順が入れ替わっていることがある）。
授業のない曜日・期間外の日付は、シラバスの書き間違いか古い年の写しとみて使わない。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from .academic_calendar import STATUS_CLASS, DayInfo
from .syllabus_exams import ExamLesson, ExamPlan


@dataclass(frozen=True)
class Slot:
    day: date
    period: int


def course_slots(class_days: Iterable[DayInfo], periods_by_weekday: dict[int, set[int]]) -> list[Slot]:
    """学期の日（日付順）と、曜日（0=月）ごとの時限から、その授業のコマを日付順・時限順に並べる。振替の日はその曜日として数える。"""
    out: list[Slot] = []
    for info in class_days:
        if info.status != STATUS_CLASS or info.class_weekday is None:
            continue
        for p in sorted(periods_by_weekday.get(info.class_weekday, ())):
            out.append(Slot(info.day, p))
    return out


def exam_slots(plan: ExamPlan, slots: list[Slot]) -> dict[Slot, ExamLesson]:
    """コマ → そのコマにある試験の回。"""
    if not plan or not slots or plan.total <= 0:
        return {}
    per = max(1, round(len(slots) / plan.total))
    by_day: dict[date, list[Slot]] = {}
    for s in slots:
        by_day.setdefault(s.day, []).append(s)
    out: dict[Slot, ExamLesson] = {}
    for ex in plan.lessons:
        chosen = slots[(ex.no - 1) * per : ex.no * per]
        if ex.written is not None and ex.written in by_day and all(s.day != ex.written for s in chosen):
            same = by_day[ex.written]
            if len(same) <= per:
                chosen = same
            else:
                # 2限続きの日なら、回の番号から前の時限か後の時限かを決める
                i = ((ex.no - 1) * per) % len(same)
                chosen = same[i : i + per]
        for s in chosen:
            out.setdefault(s, ex)
    return out
