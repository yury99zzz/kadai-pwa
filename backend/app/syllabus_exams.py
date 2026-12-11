"""シラバスの授業計画から、試験らしい回を拾う（カレンダーの「シラバスからの目安」）。

授業計画の本文には準備学修・事後学修も書かれていて「確認テストに備える」などが多いので、
「授業内容」「講義内容」の部分だけを見る。小テスト・確認テスト・特性試験（実験）などは拾わない。
試験の解説・返却だけの回も拾わない。あくまで目安で、正式な日程はメンバーが入れる予定で上書きする。
"""

from __future__ import annotations

import json
import re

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
