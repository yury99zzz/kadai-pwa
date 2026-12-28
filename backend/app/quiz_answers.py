"""採点済み結果から共有可能な正答を抽出する。位置だけで別の問題を対応付けない。"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .models import CanvasLink, QuizResultSnapshot, User


def plain(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]*>", "", value))


def choices(data: dict) -> list[dict]:
    value = data.get("choices") or []
    if isinstance(value, dict):
        value = list(value.values())
    return value if isinstance(value, list) else []


def identity(item: dict, session_item: dict | None = None) -> dict:
    data = item.get("interaction_data") or {}
    session_item = session_item or {}
    def pairs(cs):
        return sorted([[str(c["id"]), str(c.get("item_body") or "")] for c in cs])
    return {"version": 2, "id": str(item.get("id", "")), "body": item.get("item_body") or "",
            "slug": (item.get("interaction_type") or {}).get("slug", ""),
            "choices": pairs(choices(data)),
            "blanks": [[str(b["id"]), b.get("answer_type", ""), pairs(choices(b))]
                       for b in data.get("blanks") or []],
            "context": {"stimulus": session_item.get("stimulus"), "stimulus_key": session_item.get("stimulus_key"),
                        "properties": item.get("properties") or {},
                        "response_type": item.get("user_response_type"),
                        "settings": {k: v for k, v in data.items() if k not in ("choices", "blanks", "shuffled_order")}}}


def extract_answers(items: list[dict], results: list[dict]) -> tuple[list[dict], bool]:
    questions = [s for s in items if (s.get("item", {}).get("interaction_type") or {}).get("slug") != "no-interaction"]
    by_position = {r.get("position"): r for r in results}
    if len(by_position) != len(results) or len({s.get("position") for s in items}) != len(items):
        return [], False
    all_correct = bool(questions) and len(by_position) == len(results)
    out = []
    for si in questions:
        item = si.get("item") or {}
        result = by_position.get(si.get("position")) or {}
        if result.get("item_id") is not None and str(result["item_id"]) != str(item.get("id")):
            all_correct = False
            continue
        scored = result.get("scored_data") or {}
        # 欠けた結果・記述・部分点・満点だけでは全問正解とは判定しない。
        all_correct &= scored.get("correct") is True
        value = scored.get("value")
        key = identity(item, si)
        data = item.get("interaction_data") or {}
        lines, response = [], None
        if key["slug"] == "matching":
            # 組み合わせ（整合）：value は [{id: 左の問いのID, user_responded: 選んだ右の語句, result_score}]（2026-12-11 実測）
            questions = [q for q in data.get("questions") or [] if isinstance(q, dict)]
            options = {a for a in data.get("answers") or [] if isinstance(a, str)}
            picked = {str(v["id"]): v for v in value if isinstance(v, dict) and v.get("id") is not None} if isinstance(value, list) else {}
            pairs = {}
            for n, q in enumerate(questions):
                v = picked.get(str(q.get("id")))
                text = v.get("user_responded") if v else None
                if isinstance(text, str) and text in options:
                    # 本人が正解した組だけ表示する（部分点の組は正しいと言えるが、0点の組は推測しない）
                    if type(v.get("result_score")) in (int, float) and v["result_score"] > 0:
                        lines.append({"label": _match_label(q, n), "answers": [text]})
                    pairs[str(q["id"])] = text
            # 自動入力には、設問全体が完全正解で、全部の問いがそろった本人の回答だけを使う
            if scored.get("correct") is True and questions and len(pairs) == len(questions):
                response = pairs
            else:
                all_correct = False
            if lines:
                out.append({"identity": key, "response": response, "lines": lines})
            continue
        if not isinstance(value, dict):
            all_correct = False
            continue

        def pick(cs, scores):
            if not isinstance(scores, dict):
                return []
            return sorted([c for c in cs if isinstance(scores.get(str(c["id"])), dict)
                    and type(scores[str(c["id"])].get("result_score")) in (int, float)
                    and scores[str(c["id"])]["result_score"] > 0], key=lambda c: str(c["id"]))

        if key["slug"] in ("choice", "true-false", "multi-answer"):
            selected = pick(choices(data), value)
            # 自動選択には、その設問で完全正解した本人の回答だけを使う。
            verified = scored.get("correct") is True
            if verified:
                selected = [c for c in choices(data) if isinstance(value.get(str(c["id"])), dict)
                            and value[str(c["id"])].get("user_responded") is True]
                selected.sort(key=lambda c: str(c["id"]))
            if selected:
                lines.append({"label": "", "answers": [plain(c.get("item_body") or "") for c in selected]})
                if key["slug"] == "multi-answer":
                    if verified:
                        response = [str(c["id"]) for c in selected]
                elif verified and len(selected) == 1:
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
                if blank.get("answer_type") == "openEntry":
                    # 文字を入力する空欄：{correct, correct_answer, user_response}（2026-12-11 実測）。
                    # 正解した本人の入力をそのまま使う。不正解なら Canvas が返した correct_answer を表示だけに使う。
                    if not isinstance(score, dict):
                        continue
                    mine, shown = score.get("user_response"), score.get("correct_answer")
                    verified = scored.get("correct") is True and score.get("correct") is True
                    text = mine if score.get("correct") is True else shown
                    if isinstance(text, (str, int, float)) and not isinstance(text, bool) and str(text).strip():
                        lines.append({"label": f"空欄{n + 1}", "answers": [str(text)]})
                    if verified and isinstance(mine, str) and mine.strip():
                        filled.append({"id": str(blank["id"]), "value": mine, "type": "Text"})
                    continue
                selected = pick(choices(blank), score.get("value")) if isinstance(score, dict) else []
                verified = scored.get("correct") is True and isinstance(score, dict) and score.get("correct") is True
                if verified:
                    scores = score.get("value") or {}
                    selected = [c for c in choices(blank) if isinstance(scores.get(str(c["id"])), dict)
                                and scores[str(c["id"])].get("user_responded") is True]
                if selected:
                    lines.append({"label": f"空欄{n + 1}", "answers": [plain(c.get("item_body") or "") for c in selected]})
                if verified and len(selected) == 1:
                    filled.append({"id": str(blank["id"]), "value": str(selected[0]["id"]), "type": "Text"})
            if blanks and len(filled) == len(blanks):
                response = filled
        elif key["slug"] == "numeric":
            correct = value.get("user_response") if scored.get("correct") is True else value.get("correct_answer")
            if isinstance(correct, (str, int, float)):
                lines.append({"label": "", "answers": [str(correct)]})
                # 範囲・許容誤差などの文字列を数値の回答として送らない。
                if scored.get("correct") is True and re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", str(correct).strip()):
                    response = str(correct)
        # 正解を自動入力できる形で取り出せなかった設問があれば、全問正解とは扱わない
        # （正誤だけ true でも、未対応の形式の正解が抜けたまま「全問正解」の通知・取得停止にならないように）
        if response is None:
            all_correct = False
        if lines:
            out.append({"identity": key, "response": response, "lines": lines})
    return out, bool(all_correct)


def _match_label(question: dict, n: int) -> str:
    text = re.sub(r"\s+", " ", plain(str(question.get("item_body") or ""))).strip()
    return (text[:24] + "…") if len(text) > 24 else (text or f"組{n + 1}")


def shared_catalog(db: Session, assignment_id: str, now: datetime, *, checked_after: datetime | None = None) -> dict:
    rows = db.execute(select(QuizResultSnapshot).join(User, User.id == QuizResultSnapshot.user_id)
        .outerjoin(CanvasLink, CanvasLink.user_id == User.id).where(
            QuizResultSnapshot.assignment_id == assignment_id,
            User.quiz_data_consent.is_(True),
            QuizResultSnapshot.status == "available",
            (QuizResultSnapshot.checked_at >= checked_after) if checked_after is not None else or_(
                QuizResultSnapshot.all_correct.is_(True),
                QuizResultSnapshot.checked_at >= now - timedelta(minutes=10),
            ),
            (CanvasLink.status == "ok") | (User.is_admin.is_(True)),
        )).scalars().all()
    variants: dict[str, dict[str, dict]] = {}
    verified_all_correct = False
    for row in rows:
        payload = json.loads(row.payload)
        if payload and all(a.get("identity", {}).get("version") == 2 for a in payload):
            verified_all_correct |= row.all_correct
        for answer in payload:
            if answer.get("identity", {}).get("version") != 2:
                continue  # 旧形式の照合・正答判定を再利用しない
            key = json.dumps(answer["identity"], sort_keys=True, ensure_ascii=False)
            candidate = json.dumps({"response": answer["response"], "lines": answer["lines"]}, sort_keys=True, ensure_ascii=False)
            variants.setdefault(key, {})[candidate] = answer
    # 同一問題に異なる採点結果がある場合は共有・自動選択に使わない。
    groups = [[a for a in v.values() if a["response"] is not None] or list(v.values()) for v in variants.values()]
    answers = [v[0] for v in groups if len(v) == 1]
    return {"answers": answers, "all_correct_detected": bool(verified_all_correct) and bool(answers),
            "conflicts": sum(len(v) > 1 for v in groups),
            "checked_at": max((r.checked_at for r in rows), default=None)}
