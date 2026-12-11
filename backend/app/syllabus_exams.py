"""シラバスの授業計画から、試験らしい回を拾う（カレンダーの「シラバスからの目安」）。

授業計画の本文には準備学修・事後学修も書かれていて「確認テストに備える」などが多いので、
「授業内容」「講義内容」の部分だけを見る。小テスト・確認テスト・特性試験（実験）などは拾わない。
試験の解説・返却だけの回も拾わない。あくまで目安で、正式な日程はメンバーが入れる予定で上書きする。

その回の本文に実施日（「12月17日」など）が書いてあれば、回の数え方より日付を使う。
週2回のQの授業は、その週の2日とも「⑦・⑧」と数えるので、回の番号だけでは2日とも目安が出てしまう。
また、シラバスでは回の順と日付の順が入れ替わっていることがある（第7回が12/17、第8回が12/14 など）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date

# 本文のうち、授業の中身を書いた部分の見出し
_CONTENT = re.compile(r"[【\[［(（]?\s*(授業内容|講義内容|授業の内容|内容|授業計画|テーマ)\s*[】\]］)）]?\s*[:：]?")
# ほかの見出し（ここから先は授業の中身ではない）
_OTHER_LABEL = re.compile(r"^\s*[【\[［]|^\s*(準備学修|事前学修|事後学修|事前学習|事後学習|準備学習|実施方法)\s*[:：(（]")
_EXAM = re.compile(
    r"(中間|期末|定期|最終|総合|総括|まとめ|授業内|学期末|平常|本)(試験|テスト|考査)(?:\s*[IⅠⅡ1-2１２①②]+)?"
    r"|達成度(?:到達|確認)?(?:試験|テスト)\s*[1-3１-３①-③]?"
    r"|到達度(?:確認)?(?:試験|テスト)\s*[1-3１-３①-③]?"
    r"|理解度(?:の)?(?:確認|到達)?(?:試験|テスト)"
    r"|(?:^|(?<=[\s、。・:：（(「]))試験(?![体機片法装置にでのをへ問対範勉準結解返後前日])"
)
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


def exam_label(body: str) -> str | None:
    """授業計画の1回分の本文から、試験の名前（「中間試験」など）を返す。試験の回でなければ None。"""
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
    return None


def lesson_number(no: object) -> int | None:
    """「第7回」「7」などから回の番号を取る。"""
    m = _LESSON_NO.search(str(no or "").translate(str.maketrans("０１２３４５６７８９", "0123456789")))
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


@dataclass
class ExamPlan:
    """シラバスの試験の回。日付が書いてある回は by_date、書いていない回は by_no（回の数え方で日を出す）。"""

    by_no: dict[int, str] = field(default_factory=dict)
    by_date: dict[date, str] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.by_no or self.by_date)


def exam_plan(plan_json: str, year: int | None) -> ExamPlan:
    """授業計画（JSON）から試験の回を、日付が分かるものは日付で、分からないものは回の番号で。

    表示の文は「第7回 授業内試験」。"""
    try:
        plan = json.loads(plan_json or "[]")
    except ValueError:
        return ExamPlan()
    out = ExamPlan()
    seen: set[int] = set()
    for item in plan if isinstance(plan, list) else []:
        if not isinstance(item, dict):
            continue
        n = lesson_number(item.get("no"))
        body = str(item.get("body") or "")
        label = exam_label(body)
        if n is None or not label or n in seen:
            continue
        seen.add(n)
        text = f"第{n}回 {label}"
        d = lesson_date(body, year)
        if d is not None:
            out.by_date.setdefault(d, text)
        else:
            out.by_no[n] = text
    return out


def exam_lessons(plan_json: str) -> dict[int, str]:
    """授業計画（JSON）から {回: 試験の名前}。"""
    try:
        plan = json.loads(plan_json or "[]")
    except ValueError:
        return {}
    out: dict[int, str] = {}
    for item in plan if isinstance(plan, list) else []:
        if not isinstance(item, dict):
            continue
        n = lesson_number(item.get("no"))
        label = exam_label(str(item.get("body") or ""))
        if n is not None and label and n not in out:
            out[n] = label
    return out
