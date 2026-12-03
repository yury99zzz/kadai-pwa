"""小テストの「みんなの回答」用に、本人の設問ごとの回答を表示用の文字列で取り出す（spec「小テストの回答共有」）。

- 正解・不正解を問わず、本人が選んだ・入力した値だけを取る。トークンや採点の内訳は含めない。
- 読めない設問・未対応の形式は出さない（推測しない）。
- 1行 = 1設問（穴埋めは空欄ごとに1行）: {"id", "position", "label", "slug", "body", "values"}
"""
from __future__ import annotations

import re
import unicodedata

from .quiz_answers import choices, plain

# これ以上長い回答は集計に使わない（長い記述が完全一致することはないので、詳細にだけ出す）
AGGREGATE_MAX_CHARS = 15
MAX_VALUE_CHARS = 2000
MAX_ROWS = 200


def _text(value) -> str:
    return re.sub(r"\s+", " ", plain(str(value))).strip()[:MAX_VALUE_CHARS]


def _row(qid, position, label, slug, body, values):
    values = [v for v in (_text(v) for v in values) if v != ""]
    if not values:
        return None
    return {"id": str(qid), "position": position, "label": label, "slug": slug,
            "body": _text(body)[:500], "values": values}


def classic_responses(rows: list[dict]) -> list[dict]:
    """クラシックの `quiz_submissions/:id/questions` の行から。"""
    out = []
    for pos, q in enumerate(rows[:MAX_ROWS]):
        kind, ans, options = q.get("question_type"), q.get("answer"), q.get("answers") or []
        qid, body = q.get("id"), q.get("question_text") or ""

        def option_text(a):
            return a.get("html") or a.get("text") or ""
        found = []
        if kind in ("multiple_choice_question", "true_false_question"):
            if ans is not None:
                hit = next((option_text(a) for a in options if str(a.get("id")) == str(ans)), None)
                if hit is not None:
                    found.append(("", "choice", [hit]))
        elif kind == "multiple_answers_question":
            if isinstance(ans, list):
                texts = sorted(option_text(a) for a in options if str(a.get("id")) in {str(v) for v in ans})
                found.append(("", "multi-answer", texts))
        elif kind in ("numerical_question", "short_answer_question", "essay_question"):
            if isinstance(ans, (str, int, float)) and not isinstance(ans, bool):
                found.append(("", "numeric" if kind == "numerical_question" else "essay", [str(ans)]))
        elif kind == "fill_in_multiple_blanks_question":
            if isinstance(ans, dict):
                for name, v in ans.items():
                    if isinstance(v, (str, int, float)):
                        found.append((f"空欄 {name}", "fill-blank", [str(v)]))
        elif kind == "multiple_dropdowns_question":
            if isinstance(ans, dict):
                for name, v in ans.items():
                    hit = next((option_text(a) for a in options
                                if str(a.get("blank_id")) == str(name) and str(a.get("id")) == str(v)), None)
                    if hit is not None:
                        found.append((f"空欄 {name}", "fill-blank", [hit]))
        for label, slug, values in found:
            row = _row(qid, pos, label, slug, body, values)
            if row:
                out.append(row)
    return out


def new_quiz_responses(items: list[dict], results: list[dict]) -> list[dict]:
    """New Quizzes の session_items と session_item_results から。"""
    by_position = {r.get("position"): r for r in results}
    out = []
    for si in items[:MAX_ROWS]:
        item = si.get("item") or {}
        slug = (item.get("interaction_type") or {}).get("slug", "")
        if slug in ("", "no-interaction"):
            continue
        result = by_position.get(si.get("position")) or {}
        if result.get("item_id") is not None and str(result["item_id"]) != str(item.get("id")):
            continue
        value = (result.get("scored_data") or {}).get("value")
        data = item.get("interaction_data") or {}
        qid, body, pos = item.get("id"), item.get("item_body") or "", si.get("position") or 0
        found = []

        def picked(cs, scores):
            if not isinstance(scores, dict):
                return []
            return sorted(c.get("item_body") or "" for c in cs
                          if isinstance(scores.get(str(c["id"])), dict) and scores[str(c["id"])].get("user_responded") is True)
        if slug in ("choice", "true-false", "multi-answer") and isinstance(value, dict):
            texts = picked(choices(data), value)
            if not texts and slug == "true-false":
                texts = [{"true": "正", "false": "誤"}.get(k, k) for k, v in sorted(value.items())
                         if isinstance(v, dict) and v.get("user_responded") is True]
            found.append(("", slug, texts))
        elif slug in ("rich-fill-blank", "fill-blank") and isinstance(value, dict):
            for n, blank in enumerate(data.get("blanks") or []):
                score = value.get(str(blank.get("id"))) or {}
                inner = score.get("value") if isinstance(score, dict) else None
                if isinstance(inner, dict):
                    found.append((f"空欄{n + 1}", "fill-blank", picked(choices(blank), inner)))
                elif isinstance(inner, (str, int, float)) and not isinstance(inner, bool):
                    found.append((f"空欄{n + 1}", "fill-blank", [str(inner)]))
        elif slug == "numeric" and isinstance(value, dict):
            v = value.get("user_response")
            if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                found.append(("", "numeric", [str(v)]))
        elif slug == "essay" and isinstance(value, str):
            found.append(("", "essay", [value]))
        for label, s, values in found:
            row = _row(qid, pos, label, s, body, values)
            if row:
                out.append(row)
    return out


def normalize_answer(value: str) -> str:
    """表記ゆれ（全角半角・大文字小文字・空白）をそろえた集計用の比較値。"""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value)).strip().casefold()
