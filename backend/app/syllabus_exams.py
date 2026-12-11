"""シラバスの授業計画から、試験らしい回を拾う（カレンダーの「シラバスからの目安」）。

授業計画の本文には準備学修・事後学修も書かれていて「確認テストに備える」などが多いので、
「授業内容」「講義内容」「実施方法」などの部分だけを見る。小テスト・確認テスト・特性試験（実験）などは拾わない。
ただし評価の欄で小テストを試験として扱っている授業（「試験(小テスト)70%」など）は、「小テスト（中間）」「小テスト（期末）」を拾う。
試験の解説・返却だけの回も拾わない。あくまで目安で、正式な日程はメンバーが入れる予定で上書きする。

その回の本文に実施日（「12月17日」など）が書いてあれば一緒に返す。どのコマに当てるかは app/exam_schedule.py。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date

# 本文のうち、授業の中身を書いた部分の見出し
_CONTENT = re.compile(
    r"[【\[［(（<＜〈]?\s*(授業内容|講義内容|授業の内容|実習内容\s*\d*|内容|授業計画|テーマ|実施方法|授\s*業\s*日)\s*[】\]］)）>＞〉]?\s*[:：]?"
)
# 見出しそのものが試験（「【試　験】」）
_EXAM_HEADING = re.compile(r"^\s*[【\[［<＜〈]\s*(試\s*験|テ\s*ス\s*ト)\s*[】\]］>＞〉]")
# ほかの見出し（ここから先は授業の中身ではない）。「[6]平常試験」のように数字で始まる括弧は見出しではない。
# 「＜期末テスト＞」のような山括弧は、授業内容の中の小見出しとして使われるので見出しとみない
_OTHER_LABEL = re.compile(
    r"^\s*[【\[［](?!\s*[\d０-９])|^\s*(準備学修|事前学修|事後学修|事前学習|事後学習|準備学習)\s*[:：(（]"
)
_EXAM = re.compile(
    r"(中間|期末|定期|最終|総合|総括|まとめ|授業内|学期末|平常|本|筆記|実技|口述|口頭)(試験|テスト|考査)(?:\s*[IⅠⅡ1-2１２①②A-CＡ-Ｃ]+)?"
    r"|達成度(?:到達|確認)?(?:試験|テスト)\s*[1-3１-３①-③]?"
    r"|到達度(?:確認)?(?:試験|テスト)\s*[1-3１-３①-③]?"
    r"|理解度(?:の)?(?:確認|到達)?(?:試験|テスト)"
    r"|(?:^|(?<=[\s、。・:：（(「＜<]))試験(?![体機片法装置にでのをへ問対範勉準結解返後前日は])"
)
# 評価の欄で小テストを試験として扱っている時だけ拾う
_QUIZ_EXAM = re.compile(r"小テスト\s*[（(]\s*(中間|期末)\s*[）)]")
_GRADING_QUIZ_IS_EXAM = re.compile(r"試験\s*[（(]\s*小テスト")
# 「（期末）」などの添え書きを飛ばしてから見る
_PAREN = re.compile(r"^\s*[（(][^）)]{0,12}[）)]")
_ONLY_REVIEW = re.compile(
    r"^\s*(?:の|に|へ)?\s*(?:解説|返却|講評|振り返り|ふりかえり|復習|に向け|に備え|向け|対策|準備|結果|フィードバック|範囲|出題|について)"
)
_LESSON_NO = re.compile(r"(\d+)")
_DATE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_ZEN = str.maketrans("０１２３４５６７８９", "0123456789")


def _content_part(body: str) -> str:
    out: list[str] = []
    inside = False
    for line in body.splitlines():
        s = line.strip()
        if _EXAM_HEADING.match(s):
            inside = True
            # 本文に試験の名前（「平常試験」など）があればそれを、なければ「試験」とする
            out.append(s[_EXAM_HEADING.match(s).end():] + " 試験")
            continue
        m = _CONTENT.match(s)
        if m:
            inside = True
            out.append(s[m.end():])
            continue
        if _OTHER_LABEL.match(line):
            inside = False
            continue
        if inside:
            out.append(line)
    if not out and len(body) < 80:
        return body
    return "\n".join(out)


def exam_label(body: str, quiz_is_exam: bool = False) -> str | None:
    """授業計画の1回分の本文から、試験の名前（「中間試験」など）を返す。試験の回でなければ None。

    quiz_is_exam：評価の欄で小テストを試験として扱っている授業か（「小テスト（中間）」を拾う）。"""
    text = _content_part(body.replace("\u3000", " "))
    for m in _EXAM.finditer(text):
        rest = text[m.end():m.end() + 24]
        p = _PAREN.match(rest)
        if p:
            rest = rest[p.end():]
        if _ONLY_REVIEW.match(rest):
            continue
        label = re.sub(r"\s+", "", m.group(0))
        if label == "本試験":
            label = "試験"
        if p and re.search(r"中間|期末", p.group(0)):
            label += "（" + ("中間" if "中間" in p.group(0) else "期末") + "）"
        return label
    if quiz_is_exam:
        q = _QUIZ_EXAM.search(text)
        if q:
            return f"小テスト（{q.group(1)}）"
    return None


def quiz_counts_as_exam(grading: str | None) -> bool:
    """評価の欄で、小テストを試験として扱っているか（「試験(小テスト)70%」）。"""
    return bool(_GRADING_QUIZ_IS_EXAM.search(re.sub(r"\s+", "", grading or "")))


def lesson_number(no: object) -> int | None:
    """「第7回」「7」などから回の番号を取る。"""
    m = _LESSON_NO.search(str(no or "").translate(_ZEN))
    return int(m.group(1)) if m else None


def lesson_date(body: str, year: int | None) -> date | None:
    """授業計画の1回分の本文に書かれた実施日。年は年度から（4〜12月はその年、1〜3月は翌年）。書いていなければ None。"""
    if year is None:
        return None
    m = _DATE.search(body.translate(_ZEN))
    if not m:
        return None
    month, day = int(m.group(1)), int(m.group(2))
    try:
        return date(year if month >= 4 else year + 1, month, day)
    except ValueError:
        return None


@dataclass(frozen=True)
class ExamLesson:
    no: int
    label: str
    # シラバスに書かれた実施日（書いていなければ None）
    written: date | None = None

    @property
    def text(self) -> str:
        return f"第{self.no}回 {self.label}"

    def tag(self, total: int) -> str:
        """確定する時の予定の種類（midterm / final）。名前に中間・期末があればそれ、なければ授業計画の後半なら期末。"""
        if re.search(r"期末|最終|学期末|総括|総合", self.label):
            return "final"
        if "中間" in self.label:
            return "midterm"
        return "final" if total and self.no > total / 2 else "midterm"


@dataclass
class ExamPlan:
    """シラバスの試験の回と、授業計画の回の数（一番大きい回の番号）。"""

    lessons: list[ExamLesson] = field(default_factory=list)
    total: int = 0

    def __bool__(self) -> bool:
        return bool(self.lessons)


def exam_plan(plan_json: str, year: int | None, grading: str | None = None) -> ExamPlan:
    """授業計画（JSON）から試験の回を拾う。"""
    try:
        plan = json.loads(plan_json or "[]")
    except ValueError:
        return ExamPlan()
    quiz = quiz_counts_as_exam(grading)
    out = ExamPlan()
    seen: set[int] = set()
    for item in plan if isinstance(plan, list) else []:
        if not isinstance(item, dict):
            continue
        n = lesson_number(item.get("no"))
        if n is None:
            continue
        out.total = max(out.total, n)
        body = str(item.get("body") or "")
        label = exam_label(body, quiz)
        if not label or n in seen:
            continue
        seen.add(n)
        out.lessons.append(ExamLesson(n, label, lesson_date(body, year)))
    return out


def exam_lessons(plan_json: str, grading: str | None = None) -> dict[int, str]:
    """授業計画（JSON）から {回: 試験の名前}。"""
    return {x.no: x.label for x in exam_plan(plan_json, None, grading).lessons}
