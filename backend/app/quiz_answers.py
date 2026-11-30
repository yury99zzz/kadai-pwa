"""採点済み結果から共有可能な正答を抽出する。位置だけで別の問題を対応付けない。"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import CanvasLink, QuizResultSnapshot, User


def plain(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]*>", "", value))


def choices(data: dict) -> list[dict]:
    value = data.get("choices") or []
    if isinstance(value, dict):
        value = list(value.values())
    return value if isinstance(value, list) else []


def identity(item: dict) -> dict:
    data = item.get("interaction_data") or {}
    def pairs(cs):
        return sorted([[str(c["id"]), str(c.get("item_body") or "")] for c in cs])
    return {"id": str(item.get("id", "")), "body": item.get("item_body") or "",
            "slug": (item.get("interaction_type") or {}).get("slug", ""),
            "choices": pairs(choices(data)),
            "blanks": [[str(b["id"]), b.get("answer_type", ""), pairs(choices(b))]
                       for b in data.get("blanks") or []]}


def extract_answers(items: list[dict], results: list[dict]) -> tuple[list[dict], bool]:
    questions = [s for s in items if (s.get("item", {}).get("interaction_type") or {}).get("slug") != "no-interaction"]
    by_position = {r.get("position"): r for r in results}
    all_correct = bool(questions) and len(by_position) == len(results)
    out = []
    for si in questions:
        item = si.get("item") or {}
        result = by_position.get(si.get("position")) or {}
        scored = result.get("scored_data") or {}
        # 欠けた結果・記述・部分点・満点だけでは全問正解とは判定しない。
        all_correct &= scored.get("correct") is True
        value = scored.get("value")
        if not isinstance(value, dict):
            continue
        key = identity(item)
        data = item.get("interaction_data") or {}
        lines, response = [], None

        def pick(cs, scores):
            if not isinstance(scores, dict):
                return []
            return sorted([c for c in cs if isinstance(scores.get(str(c["id"])), dict)
                    and type(scores[str(c["id"])].get("result_score")) in (int, float)
                    and scores[str(c["id"])]["result_score"] > 0], key=lambda c: str(c["id"]))

        if key["slug"] in ("choice", "true-false", "multi-answer"):
            selected = pick(choices(data), value)
            if selected:
                lines.append({"label": "", "answers": [plain(c.get("item_body") or "") for c in selected]})
                if key["slug"] == "multi-answer":
                    if scored.get("correct") is True:
                        response = [str(c["id"]) for c in selected]
                elif len(selected) == 1:
                    value_id = str(selected[0]["id"])
                    if key["slug"] == "true-false":
                        response = (value_id == "true") if value_id in ("true", "false") else None
                    else:
                        response = value_id
        elif key["slug"] in ("rich-fill-blank", "fill-blank"):
            blanks = data.get("blanks") or []
            filled = []
            for n, blank in enumerate(blanks):
                score = value.get(str(blank["id"])) or {}
                selected = pick(choices(blank), score.get("value")) if isinstance(score, dict) else []
                if selected:
                    lines.append({"label": f"空欄{n + 1}", "answers": [plain(c.get("item_body") or "") for c in selected]})
                if len(selected) == 1:
                    filled.append({"id": str(blank["id"]), "value": str(selected[0]["id"]), "type": "Text"})
            if blanks and len(filled) == len(blanks):
                response = filled
        elif key["slug"] == "numeric":
            correct = value.get("correct_answer")
            if correct is None and scored.get("correct") is True:
                correct = value.get("user_response")
            if isinstance(correct, (str, int, float)):
                lines.append({"label": "", "answers": [str(correct)]})
                # 範囲・許容誤差などの文字列を数値の回答として送らない。
                if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", str(correct).strip()):
                    response = str(correct)
        if lines:
            out.append({"identity": key, "response": response, "lines": lines})
    return out, bool(all_correct)


def shared_catalog(db: Session, assignment_id: str, now: datetime) -> dict:
    rows = db.execute(select(QuizResultSnapshot).join(User, User.id == QuizResultSnapshot.user_id)
        .outerjoin(CanvasLink, CanvasLink.user_id == User.id).where(
            QuizResultSnapshot.assignment_id == assignment_id,
            QuizResultSnapshot.status == "available",
            QuizResultSnapshot.checked_at >= now - timedelta(minutes=10),
            (CanvasLink.status == "ok") | (User.is_admin.is_(True)),
        )).scalars().all()
    variants: dict[str, dict[str, dict]] = {}
    for row in rows:
        for answer in json.loads(row.payload):
            key = json.dumps(answer["identity"], sort_keys=True, ensure_ascii=False)
            candidate = json.dumps({"response": answer["response"], "lines": answer["lines"]}, sort_keys=True, ensure_ascii=False)
            variants.setdefault(key, {})[candidate] = answer
    # 同一問題に異なる採点結果がある場合は共有・自動選択に使わない。
    answers = [next(iter(v.values())) for v in variants.values() if len(v) == 1]
    return {"answers": answers, "all_correct_detected": any(r.all_correct for r in rows),
            "conflicts": sum(len(v) > 1 for v in variants.values()),
            "checked_at": max((r.checked_at for r in rows), default=None)}
