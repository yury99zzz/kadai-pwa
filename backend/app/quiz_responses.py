"""小テストの「みんなの回答」用に、本人の設問ごとの回答を表示用の文字列で取り出す（spec「小テストの回答共有」）。

- 正解・不正解を問わず、本人が選んだ・入力した値だけを取る。トークンや採点の内訳は含めない。
- 読めない設問・未対応の形式は出さない（推測しない）。
- 1行 = 1設問（穴埋めは空欄ごとに1行）: {"id", "position", "label", "slug", "body", "values"}
"""
from __future__ import annotations

import html
import json
import re
import unicodedata

from .quiz_answers import _match_label, choices, plain

# これ以上長い回答は集計に使わない（長い記述が完全一致することはないので、詳細にだけ出す）
AGGREGATE_MAX_CHARS = 15
MAX_VALUE_CHARS = 2000
MAX_ROWS = 200
# 選択肢から選ぶ設問（回答が選択肢の文字なので、長さに関係なく集計する）
CHOICE_SLUGS = {"choice", "true-false", "multi-answer", "matching"}


def _text(value) -> str:
    return re.sub(r"\s+", " ", plain(str(value))).strip()[:MAX_VALUE_CHARS]


_FORMULA = re.compile(r"<img\b[^>]*>", re.I)


def _with_formula(value) -> str:
    """数式の画像を、画像に付いている数式の文字に置き換える（クラシックの選択肢・問題文用）。
    文字がない選択肢は、置き換えないと区別できず保存できない。数式でない画像の alt（ファイル名など）は使わない。"""
    def text(m):
        attrs = {k.lower(): html.unescape(v) for k, _, v in re.findall(r"([\w-]+)\s*=\s*([\"'])(.*?)\2", m[0], re.S)}
        found = attrs.get("data-equation-content") or ""
        if not found and (attrs.get("alt") or "").strip().lower().startswith("latex:"):
            found = attrs["alt"].strip()[6:]
        return f" {html.escape(found.strip(), quote=False)} " if found.strip() else m[0]
    return _FORMULA.sub(text, str(value))


def _row(qid, position, label, slug, body, values, correct=None):
    values = [v for v in (_text(v) for v in values) if v != ""]
    if not values:
        return None
    return {"id": str(qid), "position": position, "label": label, "slug": slug,
            "body": _text(body)[:500], "values": values, "correct": correct if isinstance(correct, bool) else None}


def _question_correct(flag, rows: int):
    """設問全体の正誤を、行（空欄）ごとの正誤に直す。複数の空欄は、全問正解の時だけ正解と言える。"""
    if flag is True:
        return True
    return False if flag is False and rows == 1 else None


def classic_history_responses(submission_data: list[dict], rows: list[dict] | None = None) -> list[dict]:
    """クラシックの `submissions/self?include[]=submission_history` の submission_data から。

    結果画面が非表示でも読める本人の回答（spec「小テストの回答共有」）。correct は設問ごとの正誤（採点済みの時だけ bool）。
    選択式は `text` に選択肢のIDが入っている（2026-12-03 実測）ので、問題一覧（rows）が読めれば選択肢の文字に直す。
    読めない時は、IDのままでは意味が通らないので、その設問は保存しない（推測しない）。
    """
    by_id = {str(q.get("id")): q for q in (rows or [])}

    def option(q, value, blank=None):
        for a in (q.get("answers") or []):
            if str(a.get("id")) == str(value) and (blank is None or str(a.get("blank_id")) == str(blank)):
                return _with_formula(a.get("html") or a.get("text") or "") or None
        return None

    out = []
    for pos, d in enumerate(submission_data[:MAX_ROWS]):
        if not isinstance(d, dict) or d.get("question_id") is None:
            continue
        q = by_id.get(str(d["question_id"]), {})
        kind = q.get("question_type")
        found = []
        text = d.get("text")
        if kind in ("multiple_choice_question", "true_false_question") or (
                not kind and d.get("answer_id") is not None and str(text) == str(d.get("answer_id"))):
            hit = option(q, d.get("answer_id") if d.get("answer_id") is not None else text)
            if hit:
                found.append(("", "choice", hit))
            # 選択肢の文字に直せない時は保存しない
        elif isinstance(text, str) and text.strip():
            found.append(("", "essay", text))
        for key in sorted(k for k in d if k.startswith("answer_for_")):
            name = key[len("answer_for_"):]
            value = d[key]
            if kind == "multiple_dropdowns_question":
                # ドロップダウンは、IDから選択肢の文字に直す
                value = option(q, d.get(f"answer_id_for_{name}") if d.get(f"answer_id_for_{name}") is not None else value, name)
            if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                found.append((f"空欄 {name}", "choice" if kind == "multiple_dropdowns_question" else "fill-blank", str(value)))
        for label, slug, value in found:
            row = _row(d["question_id"], pos, label, slug, "", [value], _question_correct(d.get("correct"), len(found)))
            if row:
                # 空欄が複数ある設問が、全体では正解にならなかった印。どの空欄が違うかは分からない
                if len(found) > 1 and d.get("correct") in (False, "partial"):
                    row["whole"] = False
                out.append(row)
    return out


def add_question_bodies(responses: list[dict], rows: list[dict]) -> list[dict]:
    """問題一覧が読めた時だけ、設問の本文を足す（読めなければ空のまま）。"""
    bodies = {str(q.get("id")): _text(_with_formula(q.get("question_text") or ""))[:500] for q in rows}
    for r in responses:
        r["body"] = r.get("body") or bodies.get(r["id"], "")
    return responses


def classic_responses(rows: list[dict]) -> list[dict]:
    """クラシックの `quiz_submissions/:id/questions` の行から。"""
    out = []
    for pos, q in enumerate(rows[:MAX_ROWS]):
        kind, ans, options = q.get("question_type"), q.get("answer"), q.get("answers") or []
        qid, body = q.get("id"), _with_formula(q.get("question_text") or "")

        def option_text(a):
            return _with_formula(a.get("html") or a.get("text") or "")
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
        scored = result.get("scored_data") or {}
        value = scored.get("value")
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
                elif isinstance(score, dict) and isinstance(score.get("user_response"), (str, int, float)) \
                        and not isinstance(score.get("user_response"), bool):
                    # 文字を入力する空欄（openEntry）は user_response に入る（2026-12-11 実測）
                    found.append((f"空欄{n + 1}", "fill-blank", [str(score["user_response"])]))
        elif slug == "matching" and isinstance(value, list):
            # 組み合わせ（整合）：[{id: 問いのID, user_responded: 選んだ語句}]（2026-12-11 実測）
            picked_by_id = {str(v.get("id")): v.get("user_responded") for v in value if isinstance(v, dict)}
            for n, q in enumerate(q for q in data.get("questions") or [] if isinstance(q, dict)):
                text = picked_by_id.get(str(q.get("id")))
                if isinstance(text, str):
                    found.append((_match_label(q, n), "matching", [text]))
        elif slug == "numeric" and isinstance(value, dict):
            v = value.get("user_response")
            if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                found.append(("", "numeric", [str(v)]))
        elif slug == "essay" and isinstance(value, str):
            found.append(("", "essay", [value]))
        for label, s, values in found:
            row = _row(qid, pos, label, s, body, values, _question_correct(scored.get("correct"), len(found)))
            if row:
                if len(found) > 1 and scored.get("correct") is False:
                    row["whole"] = False
                out.append(row)
    return out


def normalize_answer(value: str) -> str:
    """表記ゆれ（全角半角・大文字小文字・空白）をそろえた集計用の比較値。"""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value)).strip().casefold()


# ---- 集計・詳細（DBのみ参照。Canvasは呼ばない） ----

def _correct_sets(catalog_answers: list[dict]) -> dict[str, dict[str, set[str]]]:
    """共有された正答（確認済み）から、問題ID → 空欄の名前 → 正解の集合（正規化済み）を作る。"""
    out: dict[str, dict[str, set[str]]] = {}
    for a in catalog_answers:
        qid = str((a.get("identity") or {}).get("id", ""))
        sets = out.setdefault(qid, {})
        for line in a.get("lines") or []:
            label = line.get("label") or ""
            for text in line.get("answers") or []:
                key = normalize_answer(plain(str(text)))
                if "：" in str(text) and not label:
                    name, _, rest = str(text).partition("：")
                    sets.setdefault(f"空欄 {name.strip()}", set()).add(normalize_answer(plain(rest)))
                sets.setdefault(label, set()).add(key)
    return out


def _is_correct(correct: dict[str, set[str]], label: str, values: list[str]) -> bool | None:
    """正解が確認できている設問だけ True / False。確認できていなければ None（未確認）。"""
    known = correct.get(label)
    if not known:
        return None
    return {normalize_answer(v) for v in values} == known


def _members(db, assignment_id: str):
    from sqlalchemy import select
    from .models import CanvasLink, QuizResultSnapshot, User
    rows = db.execute(select(QuizResultSnapshot, User).join(User, User.id == QuizResultSnapshot.user_id)
        .outerjoin(CanvasLink, CanvasLink.user_id == User.id).where(
            QuizResultSnapshot.assignment_id == assignment_id,
            QuizResultSnapshot.responses.is_not(None),
            QuizResultSnapshot.status.not_in(("unsubmitted", "excluded")),
            # 本人が「みんなの回答に出す」を切っている人は、集計にも詳細にも入れない
            User.quiz_share_answers.is_(True),
            User.quiz_data_consent.is_(True),
            # 連携が残っている人の統計は、トークンが切れて status が invalid になっても残す。連携を解除した人は外す
            CanvasLink.user_id.is_not(None) | (User.is_admin.is_(True)))
        .order_by(User.id)).all()
    import json
    out = []
    for snap, user in rows:
        try:
            responses = json.loads(snap.responses)
        except ValueError:
            continue
        if isinstance(responses, list):
            out.append((snap, user, responses))
    return out


def _group_correct(flags: list, cset, label: str, values: list[str]) -> bool | None:
    """同じ回答をした人のうち、1人でも正解になっていれば正解。全員が不正解なら不正解。分からなければ None。
    採点結果が取れない時だけ、共有された正答（New Quizzes）で補う。"""
    if True in flags:
        return True
    if flags and all(f is False for f in flags):
        return False
    return _is_correct(cset, label, values)


def verified_answers(db, assignment_id: str) -> dict:
    """設問全体が正解と採点された回答だけを、氏名なしで返す（クラシックの一括入力用。spec「クラシックの一括入力」）。

    - `correct` が True の設問だけ（None・False・複数空欄で一部だけ正解の設問は使わない）。
    - 正解の回答が複数種類ある時（大文字小文字の違い、先生が複数の正答を認めている等）は、確認した人が多い方を1つ選ぶ。
      どれも採点で正解とされた回答なので、どれを選んでも正解になる。同数なら表記の小さい方（毎回同じになるように）。
    - 誰の回答かは返さない。確認した人数だけ返す。
    """
    candidates: dict[str, dict[str, int]] = {}
    members = _members(db, assignment_id)
    for _, _, responses in members:
        by_question: dict[str, list[dict]] = {}
        for r in responses:
            by_question.setdefault(str(r["id"]), []).append(r)
        for qid, rows in by_question.items():
            if any(r.get("correct") is not True for r in rows):
                continue
            key = json.dumps(sorted([r.get("label") or "", list(r["values"])] for r in rows), ensure_ascii=False)
            counts = candidates.setdefault(qid, {})
            counts[key] = counts.get(key, 0) + 1
    questions = []
    for qid, counts in candidates.items():
        key, supporters = min(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        questions.append({"id": qid, "supporters": supporters,
                          "rows": [{"label": label, "values": values} for label, values in json.loads(key)]})
    questions.sort(key=lambda q: q["id"])
    return {"questions": questions, "checked_at": max((s.checked_at for s, _, _ in members), default=None)}


def _by_question(responses: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in responses:
        out.setdefault(str(r["id"]), []).append(r)
    return out


def _combination(rows: list[dict]) -> str:
    return json.dumps(sorted([r.get("label") or "", sorted(normalize_answer(v) for v in r["values"])] for r in rows), ensure_ascii=False)


_UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)


def _question_key(identity: dict) -> str | None:
    """先生が問題を直しても変わらない目印（New Quizzes）。直すと問題のIDは新しくなるが、空欄・選択肢のIDは残る
    （2026-12-24 本番の記録で確認）。空欄は「空欄1」のように順番で呼ぶので、並びも同じ時だけ同じとみなす。
    画面側の bulkFill.ts questionKey と同じ作り方。IDが世界で1つの形（UUID）でない問題は、目印なし。"""
    blanks = [b for b in identity.get("blanks") or []]
    names = [str(b[0]) for b in blanks]
    options = [str(c[0]) for c in identity.get("choices") or []]
    main = names or options
    if not main or not all(_UUID.fullmatch(x) for x in main):
        return None
    options += [str(c[0]) for b in blanks for c in b[2]]
    return "|".join([str(identity.get("slug") or ""), ",".join(names), ",".join(sorted(options))])


def _versions(members) -> tuple[dict[str, list[str]], dict[str, str]]:
    """問題のID → 同じ問題のID（古い順）と、問題のID → 目印。先生が途中で直した問題をまとめて数えるため。

    次の時はまとめない：同じ人が両方に答えている（別の問題）、直す前と後で正解が食い違う（答えが変わった）。
    """
    keys: dict[str, str] = {}
    for snap, _, _ in members:
        try:
            payload = json.loads(getattr(snap, "payload", None) or "[]")
        except ValueError:
            continue
        for a in payload if isinstance(payload, list) else []:
            identity = a.get("identity") if isinstance(a, dict) else None
            if isinstance(identity, dict) and identity.get("version") == 2 and (key := _question_key(identity)):
                keys[str(identity.get("id"))] = key
    ok: dict[str, set[str]] = {}
    bad: dict[str, set[str]] = {}
    apart: set[str] = set()
    for _, _, responses in members:
        mine: set[str] = set()
        for qid, rows in _by_question(responses).items():
            ok.setdefault(qid, set())
            if all(r.get("correct") is True for r in rows):
                ok[qid].add(_combination(rows))
            elif any(r.get("whole") is False or r.get("correct") is False for r in rows):
                bad.setdefault(qid, set()).add(_combination(rows))
            if (key := keys.get(qid)) is not None:
                if key in mine:
                    apart.add(key)
                mine.add(key)
    groups: dict[str, list[str]] = {}
    for qid in ok:
        if qid in keys:
            groups.setdefault(keys[qid], []).append(qid)
    for key, ids in groups.items():
        ids.sort(key=lambda q: (len(q), q))  # IDは作った順に大きくなる
        for a in ids:
            for b in ids:
                if a != b and (ok[a] & bad.get(b, set()) or (ok[a] and ok[b] and not ok[a] & ok[b])):
                    apart.add(key)
    versions = {qid: [qid] for qid in ok}
    for key, ids in groups.items():
        if key not in apart:
            versions.update({qid: ids for qid in ids})
    return versions, {qid: key for qid, key in keys.items() if qid in ok and key not in apart}


def suggested_answers(db, assignment_id: str) -> dict:
    """一括入力の材料。設問ごとに、正解と採点された回答、なければ多数派を、氏名なしで返す（spec「一括入力」）。

    - kind = correct：設問全体が正解と採点された回答（verified_answers と同じもの）
    - kind = majority：空欄ごとに一番多い回答。不正解と採点された回答は候補から外す
      - tied：同じ人数の回答がほかにもある
      - rejected：この組み合わせで出した人が、全体では正解にならなかった（どこかの空欄が違う）
    - kind = none：出ている回答が、すべて不正解と採点されている
    先生が途中で直した問題は、直す前と後の回答を合わせて数える（_versions）。別の版でだけ正解の回答は、
    今も正解とは言い切れないので kind = majority とし、revised（before＝直す前の正解、after＝直した後の正解）を付ける。
    """
    verified = {q["id"]: q for q in verified_answers(db, assignment_id)["questions"]}
    members = _members(db, assignment_id)
    versions, keys = _versions(members)
    people: dict[str, list[list[dict]]] = {}
    for _, _, responses in members:
        for qid, rows in _by_question(responses).items():
            people.setdefault(qid, []).append(rows)
    questions = []
    for qid in sorted(people):
        ids = versions[qid]
        answers = [rows for i in ids for rows in people[i]]
        base = {"id": qid, "key": keys.get(qid), "answered": len(answers), "tied": False, "rejected": False, "revised": None}
        if qid in verified:
            questions.append({**base, "kind": "correct", "supporters": verified[qid]["supporters"], "rows": verified[qid]["rows"]})
            continue
        # 正解と採点された版のうち、いちばん近い版（同じ近さなら前の版）
        at = ids.index(qid)
        near = min((i for i in ids if i in verified), key=lambda i: (abs(ids.index(i) - at), ids.index(i)), default=None)
        if near is not None:
            questions.append({**base, "kind": "majority", "supporters": verified[near]["supporters"], "rows": verified[near]["rows"],
                              "revised": "before" if ids.index(near) < at else "after"})
            continue
        groups: dict[str, dict[str, dict]] = {}
        for rows in answers:
            for r in rows:
                key = json.dumps(sorted(normalize_answer(v) for v in r["values"]), ensure_ascii=False)
                g = groups.setdefault(r.get("label") or "", {}).setdefault(key, {"count": 0, "wrong": False, "texts": {}})
                g["count"] += 1
                g["wrong"] = g["wrong"] or r.get("correct") is False
                text = json.dumps(r["values"], ensure_ascii=False)
                g["texts"][text] = g["texts"].get(text, 0) + 1
        picked, counts, tied = [], [], False
        for label, found in sorted(groups.items()):
            usable = sorted((g for g in found.values() if not g["wrong"]), key=lambda g: (-g["count"], min(g["texts"])))
            if not usable:
                continue
            tied = tied or (len(usable) > 1 and usable[0]["count"] == usable[1]["count"])
            text = min(usable[0]["texts"].items(), key=lambda kv: (-kv[1], kv[0]))[0]
            picked.append({"label": label, "values": json.loads(text)})
            counts.append(usable[0]["count"])
        if not picked:
            questions.append({**base, "kind": "none", "supporters": 0, "rows": []})
            continue
        rejected = {_combination(rows) for rows in answers if any(r.get("whole") is False for r in rows)}
        questions.append({**base, "kind": "majority", "supporters": min(counts), "rows": picked,
                          "tied": tied, "rejected": _combination(picked) in rejected})
    return {"questions": questions, "checked_at": max((s.checked_at for s, _, _ in members), default=None)}


def build_summary(db, assignment_id: str, catalog_answers: list[dict] | None = None) -> dict:
    """設問ごとの人数・％（氏名なし）。15文字以上の回答は集計せず、件数だけ返す。

    先生が途中で直した問題は1つにまとめる（_versions）。id と本文は一番新しい版、ids は古い順の全部の版。
    answers の correct_ids は、その回答が正解と分かっている版。
    """
    members = _members(db, assignment_id)
    correct = _correct_sets(catalog_answers or [])
    versions, keys = _versions(members)
    questions: dict[tuple[str, str], dict] = {}
    # 全員が「全体では正解にならなかった」設問。多数派でも正しいとは言えないことを画面で伝える
    graded: dict[str, list[bool]] = {}
    for _, _, responses in members:
        for qid, rows in _by_question(responses).items():
            graded.setdefault(versions[qid][-1], []).append(any(r.get("whole") is False or r.get("correct") is False for r in rows))
        for r in responses:
            qid = str(r["id"])
            ids = versions[qid]
            key = (ids[-1], r.get("label") or "")
            q = questions.setdefault(key, {"at": -1, "answered": 0, "long": 0, "groups": {}})
            if ids.index(qid) > q["at"]:
                q.update({"at": ids.index(qid), "position": r.get("position", 0), "slug": r.get("slug", ""), "body": r.get("body", "")})
            q["answered"] += 1
            text = "、".join(r["values"])
            # 15文字以上の回答は、自由記述の時だけ集計に使わない。選択式は選択肢の文字が長くても集計する
            if len(text) >= AGGREGATE_MAX_CHARS and r.get("slug") not in CHOICE_SLUGS:
                q["long"] += 1
                continue
            g = q["groups"].setdefault(normalize_answer("\n".join(sorted(r["values"]))), {"text": text, "values": r["values"], "count": 0, "flags": {}})
            g["count"] += 1
            g["flags"].setdefault(qid, []).append(r.get("correct"))
    out = []
    for (qid, label), q in sorted(questions.items(), key=lambda kv: (kv[1]["position"], kv[0][1])):
        answers = []
        for g in sorted(q["groups"].values(), key=lambda g: (-g["count"], g["text"])):
            verdicts = {i: _group_correct(flags, correct.get(i, {}), label, g["values"]) for i, flags in g["flags"].items()}
            answers.append({"text": g["text"], "count": g["count"], "percent": round(g["count"] * 100 / q["answered"]),
                            "correct": True if True in verdicts.values() else False if all(v is False for v in verdicts.values()) else None,
                            "correct_ids": [i for i in versions[qid] if verdicts.get(i) is True]})
        out.append({"id": qid, "ids": versions[qid], "key": keys.get(qid), "label": label, "slug": q["slug"], "body": q["body"],
                    "answered": q["answered"], "long_count": q["long"], "correct_known": any(a["correct"] is True for a in answers),
                    "none_correct": all(graded[qid]), "answers": answers})
    return {"respondents": len(members), "questions": out,
            "checked_at": max((s.checked_at for s, _, _ in members), default=None)}


def build_detail(db, assignment_id: str, viewer_id: int, catalog_answers: list[dict] | None = None) -> dict:
    """誰がどう答えたか（氏名つき）。得点の高い順。"""
    members = _members(db, assignment_id)
    correct = _correct_sets(catalog_answers or [])
    people = []
    for snap, user, responses in members:
        people.append({"name": user.display_name, "is_me": user.id == viewer_id,
                       "score": snap.score, "points_possible": snap.points_possible,
                       "submitted_at": snap.submitted_at,
                       "answers": [{"id": str(r["id"]), "label": r.get("label") or "", "position": r.get("position", 0),
                                    "body": r.get("body", ""), "values": r["values"],
                                    "correct": r["correct"] if isinstance(r.get("correct"), bool)
                                    else _is_correct(correct.get(str(r["id"]), {}), r.get("label") or "", r["values"])}
                                   for r in sorted(responses, key=lambda r: (r.get("position", 0), r.get("label") or ""))]})
    people.sort(key=lambda p: (-(p["score"] if p["score"] is not None else -1), p["name"]))
    return {"members": people}
