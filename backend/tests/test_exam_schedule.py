"""シラバスの試験の回を、授業のコマ（日付と時限）に当てる（app/exam_schedule.py）と、試験の回の拾い方。

授業の形ごとに、2026年度のシラバスに書かれた実施日と同じになることを確かめる。
"""

from __future__ import annotations

import json
from datetime import date, timedelta

from app.academic_calendar import STATUS_CLASS, STATUS_NO_CLASS, DayInfo
from app.exam_schedule import Slot, course_slots
from app.exam_schedule import exam_slots as _exam_slots
from app.syllabus_exams import ExamLesson, ExamPlan, exam_label, exam_plan, quiz_counts_as_exam


def _days(start: date, weeks: int, no_class: set[date] = frozenset()) -> list[DayInfo]:
    """start からの平日（祝日などの授業なしの日を除く）。"""
    out = []
    for i in range(weeks * 7):
        d = start + timedelta(days=i)
        if d.weekday() >= 5:
            continue
        cls = d not in no_class
        out.append(DayInfo(d, None, STATUS_CLASS if cls else STATUS_NO_CLASS, d.weekday() if cls else None))
    return out


def exam_slots(plan: ExamPlan, slots: list[Slot]) -> dict[Slot, str]:
    return {s: ex.text for s, ex in _exam_slots(plan, slots).items()}


def _plan(*lessons: ExamLesson, total: int = 14) -> ExamPlan:
    return ExamPlan(list(lessons), total)


# 2026年度 4Q は 11/20（金）から。12/28〜1/8 は冬休み
Q4 = _days(date(2026, 11, 16), 11, no_class={date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18), date(2026, 11, 19)}
           | {date(2026, 12, 28) + timedelta(days=i) for i in range(12)} | {date(2027, 1, 11)})
MON, TUE, WED, THU, FRI = range(5)


def test_twice_a_week_counts_both_days_in_order() -> None:
    """週2日（月1・木1）：月・木の授業日を日付順に数える。第7回は月曜でなく、その週の2日目。"""
    slots = course_slots(Q4, {MON: {1}, THU: {1}})
    assert [s.day for s in slots[:4]] == [date(2026, 11, 23), date(2026, 11, 26), date(2026, 11, 30), date(2026, 12, 3)]
    got = exam_slots(_plan(ExamLesson(14, "授業内試験")), slots)
    assert got == {Slot(slots[13].day, 1): "第14回 授業内試験"}


def test_written_date_wins_when_the_syllabus_swaps_lessons() -> None:
    """生物環境科学：第7回が12/17（木）、第8回が12/14（月）と、シラバスで順が入れ替わっている。"""
    slots = course_slots(Q4, {MON: {1}, THU: {1}})
    assert slots[6].day == date(2026, 12, 14)  # 数えると第7回は12/14
    got = exam_slots(_plan(ExamLesson(7, "授業内試験", date(2026, 12, 17))), slots)
    assert got == {Slot(date(2026, 12, 17), 1): "第7回 授業内試験"}


def test_written_date_on_a_day_without_this_class_is_ignored() -> None:
    """書かれた日がその授業のない曜日（シラバスの書き間違い・古い年の写し）なら、数えた日を使う。"""
    slots = course_slots(Q4, {MON: {1}, THU: {1}})
    got = exam_slots(_plan(ExamLesson(7, "中間試験", date(2026, 12, 16))), slots)  # 水曜
    assert got == {Slot(date(2026, 12, 14), 1): "第7回 中間試験"}


def test_two_periods_in_a_row_one_lesson_each() -> None:
    """2限続き（火3・火4）で14回：1日に2回ずつ。第7回は4日目の3限だけ、第8回は4限。"""
    slots = course_slots(Q4, {TUE: {3, 4}})
    day4 = sorted({s.day for s in slots})[3]
    assert exam_slots(_plan(ExamLesson(7, "中間試験")), slots) == {Slot(day4, 3): "第7回 中間試験"}
    assert exam_slots(_plan(ExamLesson(8, "中間試験")), slots) == {Slot(day4, 4): "第8回 中間試験"}


def test_two_periods_in_a_row_seven_lessons() -> None:
    """2限続きで7回しかない授業：1回が2コマ。第4回は4日目の3・4限。"""
    slots = course_slots(Q4, {TUE: {3, 4}})
    day4 = sorted({s.day for s in slots})[3]
    got = exam_slots(_plan(ExamLesson(4, "中間試験"), total=7), slots)
    assert got == {Slot(day4, 3): "第4回 中間試験", Slot(day4, 4): "第4回 中間試験"}


def test_twice_a_week_two_periods_each_day() -> None:
    """週2日・2限続き（月3・4、木3・4）で14回：1回が2コマ。第7回は4日目（その週の2日目）。"""
    slots = course_slots(Q4, {MON: {3, 4}, THU: {3, 4}})
    days = sorted({s.day for s in slots})
    got = exam_slots(_plan(ExamLesson(7, "中間試験")), slots)
    assert got == {Slot(days[6], 3): "第7回 中間試験", Slot(days[6], 4): "第7回 中間試験"}
    assert days[6].weekday() == MON


def test_written_date_on_a_two_period_day_picks_the_period_by_lesson_number() -> None:
    slots = course_slots(Q4, {TUE: {3, 4}})
    day5 = sorted({s.day for s in slots})[4]
    got = exam_slots(_plan(ExamLesson(7, "中間試験", day5)), slots)
    assert got == {Slot(day5, 3): "第7回 中間試験"}


def test_no_lessons_or_no_slots() -> None:
    assert exam_slots(ExamPlan(), course_slots(Q4, {MON: {1}})) == {}
    assert exam_slots(_plan(ExamLesson(7, "中間試験")), []) == {}
    # 回の数よりコマが少なく、その回のコマがない
    assert exam_slots(_plan(ExamLesson(15, "期末試験"), total=15), course_slots(Q4, {MON: {1}})) == {}


# --- 試験の回の拾い方（2026年度のシラバスで拾えていなかった書き方） ---


def test_exam_label_more_ways_of_writing() -> None:
    assert exam_label("＜講義内容＞平常試験(中間、70分)･･･中間の学修到達度確認") == "平常試験（中間）"
    assert exam_label("【講義内容】(100分)\n[6]平常試験（到達度確認試験①）および解説") == "平常試験"
    assert exam_label("【実施方法】（100分）対面での筆記試験。\n【事前学修】これまでの復習") == "筆記試験"
    assert exam_label("・実施方法：(100分)１）平常試験（中間）２）試験の解説\n・事前学修：(120分)試験に備え") == "平常試験（中間）"
    assert exam_label("【テーマ】筆記試験A（導関数・勾配）") == "筆記試験A"
    assert exam_label("【試　　験】演習とアクティブラーニング") == "試験"
    assert exam_label("【授業内容】復習\n【試 験】小テスト(平常試験）および解説") == "小テスト（平常試験）"
    assert exam_label("【講義内容】（対面 100分）\n＜期末テスト＞\n①平常試験（期末）\n②フィードバック") == "期末テスト"
    # 拾わないもの
    assert exam_label("【事前学修】試験に備えて復習\n【授業内容】まとめ") is None
    assert exam_label("【授業内容】ドリブル，形式練習，ルールテストおよび振り返りレポート") is None
    assert exam_label("【授業内容】演習。試験は実施しない") is None
    assert exam_label("【授業内容】引張試験（その１） （1）引張試験機 （2）試験条件 （3）試験値の解析") is None


def test_quiz_midterm_only_when_grading_treats_quizzes_as_the_exam() -> None:
    body = "【授業内容】小テスト（中間）およびテスト問題の解説(100分)"
    assert quiz_counts_as_exam("試験(小テスト)70%、課題・レポート30%")
    assert not quiz_counts_as_exam("小テスト：50％　課題：50％")
    assert exam_label(body, quiz_is_exam=True) == "小テスト（中間）"
    assert exam_label(body) is None
    plan = json.dumps([{"no": "第7回", "body": body}, {"no": "第14回", "body": "【授業内容】まとめ"}], ensure_ascii=False)
    assert [x.no for x in exam_plan(plan, 2026, "試験（小テスト）70%").lessons] == [7]
    assert exam_plan(plan, 2026, "小テスト 100%").lessons == []


def _plan_json(bodies: dict[int, str], total: int = 14) -> str:
    return json.dumps([{"no": f"第{n}回", "body": bodies.get(n, "【授業内容】講義")} for n in range(1, total + 1)])


def test_exam_label_cases_found_in_members_courses() -> None:
    # 見出しが「講義と演習(200分)：」（水理学及び演習Ⅱ）
    assert exam_label("【実施方法】対面授業\n事前学修(170分)：復習\n講義と演習(200分)：第1回～第6回のまとめと中間試験、試験後は回答の解説を行う。") == "中間試験"
    assert exam_label("講義と演習(100分)：平常試験の返却，すべての講義における質疑") is None
    # 括弧の見出しそのものが試験（土質力学及び演習Ⅱ）
    assert exam_label("【講義内容】（100分）レビュー\n【平常試験(中間)及び解説】（100分）\n【事前学修】（170分）復習") == "平常試験（中間）"
    # ガイダンスで「平常試験の実施方法」を話すだけの回は拾わない
    assert exam_label("【講義内容】（50分）ガイダンス：「授業計画・平常試験の実施方法」") is None
    # 「到達度確認1」だけで試験・テストの語がない（イングリッシュスキルＤ）
    assert exam_label("【授業内容】到達度確認1 および解答と解説。Comprehension check 1 and review.") == "到達度確認1"
    # 授業内容の見出しがなく、事後学修の欄に試験を書いた回（確率統計）
    assert exam_label("【実施方法】（100分）対面授業\n【事前学修】（360分）復習\n【事後学修】（120分）中間試験（試験範囲は第1回から第6回までの内容）および問題演習") == "中間試験"
    # ふつうの事後学修の「試験の復習」は拾わない
    assert exam_label("【授業内容】講義\n【事後学修】（120分）中間試験の内容を復習する") is None
    # 説明・対策・練習・振返り・自己採点の回は拾わない（測量学・測量実習）
    assert exam_label("【講義内容】面積計算・体積計算、平常試験の説明と対策") is None
    assert exam_label("【講義内容】平常試験の振返り、自己点検") is None
    assert exam_label("【講義内容1】実技試験（AL操作検定）の練習") is None
    assert exam_label("【講義内容1】実技試験（AL操作検定）\n【講義内容2】小テスト") == "実技試験"
    # 見出しの形で試験の名前が書かれた行（無機固体化学・都市地域計画）
    assert exam_label("授業内容：\n平常試験（到達度確認１）：第１～３回の内容で実施（30分）") == "平常試験"
    assert exam_label("【講義内容】（100分）\n授業内試験（平常試験）：到達度確認") == "授業内試験"


def test_quiz_as_regular_exam_only_when_a_few_times() -> None:
    q = "【講義内容】講義、小テスト（平常試験）"
    few = exam_plan(_plan_json({4: q, 9: q, 13: q}), 2026)
    assert [e.no for e in few.lessons] == [4, 9, 13]
    assert few.lessons[0].label == "小テスト（平常試験）"
    many = exam_plan(_plan_json({n: q for n in range(1, 15)}), 2026)
    assert many.lessons == []


def test_prep_says_get_ready_for_this_lessons_exam() -> None:
    # 政治経済論：どの回の授業内容にも試験がなく、第14回の準備学修だけに「期末テストに備える」
    bodies = {n: "準備学修：前回の授業内容を復習し、確認テストに備える（120分）\n講義内容：講義" for n in range(1, 14)}
    bodies[14] = "準備学修：これまでの授業内容の復習し、期末テストに備える（30分）\n講義内容：目標達成の確認と解説（50分）"
    plan = exam_plan(_plan_json(bodies), 2026, "平常試験（期末）100％")
    assert [(e.no, e.label) for e in plan.lessons] == [(14, "期末テスト")]
    # 評価に試験がなければ拾わない
    assert exam_plan(_plan_json(bodies), 2026, "レポート100％").lessons == []
    # 「次回の期末テストに備える」は次の回のこと
    bodies[14] = "準備学修：次回の期末テストに備える\n講義内容：まとめ"
    assert exam_plan(_plan_json(bodies), 2026, "平常試験（期末）100％").lessons == []
