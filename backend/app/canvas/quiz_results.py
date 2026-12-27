"""提出済み New Quizzes の結果取得専用。take/start/submit は実装しない。"""
from __future__ import annotations

import hashlib
import time

import httpx

from .client import CanvasClient, CanvasError, CanvasRateLimited, next_link
from .new_quizzes import allowed_origin, launch_new_quizzes, normalize_new
from ..locks import canvas_request_lock
from ..quiz_answers import extract_answers
from ..quiz_responses import new_quiz_responses


class ResultReader:
    def __init__(self):
        # 起動用トークンはメモリのみ。再起動後は再発行する。
        self.launches: dict[tuple, tuple[float, dict]] = {}

    async def read(self, client: CanvasClient, course_id: int, assignment_id: int,
                   token: str, *, attempt: tuple | None = None, http: httpx.AsyncClient | None = None) -> dict:
        own = http is None
        http = http or httpx.AsyncClient(timeout=30)
        key = (hashlib.sha256(token.encode()).hexdigest(), course_id, assignment_id, attempt)
        try:
            cached = self.launches.get(key)
            if not cached or cached[0] <= time.monotonic():
                # Canvas 部分は既存クライアントの共有ロックを使う。
                # LTI の POST は認証用 native/launch のみ。
                class LaunchHttp:
                    async def post(_, url, **kwargs):
                        if httpx.URL(url).path != "/api/native/launch":
                            raise CanvasError("結果取得で許可していない通信")
                        async with canvas_request_lock().hold():
                            res = await http.post(url, **kwargs)
                        if res.status_code == 429 or (res.status_code == 403 and "rate limit" in res.text.lower()):
                            raise CanvasRateLimited("結果取得のレート制限")
                        return res
                launch = await launch_new_quizzes(client, course_id, assignment_id, http=LaunchHttp())
                if len(self.launches) >= 2000:
                    self.launches.clear()
                self.launches[key] = (time.monotonic() + 600, launch)
            else:
                launch = cached[1]

            async def get(url, headers):
                allowed_origin(url)
                async with canvas_request_lock().hold():
                    res = await http.get(url, headers=headers)
                if res.status_code == 401:
                    self.launches.pop(key, None)
                if res.status_code == 429 or (res.status_code == 403 and "rate limit" in res.text.lower()):
                    raise CanvasRateLimited("結果取得のレート制限")
                if res.status_code >= 400:
                    raise CanvasError(f"結果取得 HTTP {res.status_code}")
                return res

            access = (await get(f"{launch['lti_origin']}/api/participant_sessions/{launch['participant_session_id']}/results",
                {"Authorization": f"Bearer {launch['access_token']}", "X-Domain": launch["account_uuid"]})).json()
            info = normalize_new(access, {}, launch.get("participant_params"))
            conditions = {"attempts": info["attempts"], "lock_at": info["lock_at"]}
            permissions = (access.get("participant_session") or {}).get("view_permissions") or {}
            if (not access.get("host") or not access.get("token") or permissions.get("result_view_restricted")
                    or permissions.get("can_see_results_items") is False
                    or permissions.get("can_see_results_page") is False):
                return {**conditions, "status": "restricted", "answers": [], "all_correct": False, "monitor_reason": "results_hidden"}
            host = allowed_origin(access["host"])
            qid = str(access["quiz_api_quiz_session_id"])
            if not qid or not all(c.isalnum() or c == '-' for c in qid):
                raise CanvasError("結果のセッションIDが不正")
            headers = {"Authorization": access["token"], "AuthType": "Signature"}
            base = f"{host}/api/quiz_sessions/{qid}"
            session = (await get(base, headers)).json()
            if (session.get("quiz") or {}).get("quiz_type") in ("survey", "graded_survey"):
                return {"status": "excluded", "monitor_reason": "survey"}
            if session.get("status") != "graded":
                return {"status": "pending", "answers": [], "all_correct": False}
            result_id = str((session.get("authoritative_result") or {}).get("id") or "")
            if not result_id or not all(c.isalnum() or c == '-' for c in result_id):
                raise CanvasError("採点結果IDが不正")

            async def pages(url):
                out = []
                for _ in range(50):
                    # ページ送りによる別ホストへの認証情報送信を防ぐ。
                    if allowed_origin(url) != host:
                        raise CanvasError("結果のページ送りのホストが不正")
                    res = await get(url, headers)
                    body = res.json()
                    if not isinstance(body, list):
                        raise CanvasError("結果の配列が不正")
                    out.extend(body)
                    url = next_link(res.headers.get("link"))
                    if not url:
                        return out
                raise CanvasError("結果のページ数が上限を超えた")
            items = await pages(base + "/session_items")
            expected = (session.get("quiz") or {}).get("quiz_entries_count")
            questions = [s for s in items if (s.get("item", {}).get("interaction_type") or {}).get("slug") != "no-interaction"]
            if type(expected) is int and expected == len(items):
                if not questions:
                    return {"status": "excluded", "monitor_reason": "no_questions"}
                if all((s.get("item", {}).get("interaction_type") or {}).get("slug") in ("essay", "file-upload") for s in questions):
                    return {"status": "excluded", "monitor_reason": "subjective_only"}
            results = await pages(base + f"/results/{result_id}/session_item_results")
            answers, all_correct = extract_answers(items, results)
            all_correct = all_correct and type(expected) is int and expected > 0 and expected == len(items)
            authoritative = session.get("authoritative_result") or {}
            return {**conditions, "status": "available" if answers else "no_answers", "answers": answers, "all_correct": all_correct,
                    "monitor_reason": None if answers else "no_visible_answers",
                    "responses": new_quiz_responses(items, results),
                    "score": authoritative.get("score"), "points_possible": authoritative.get("points_possible")}
        finally:
            if own:
                await http.aclose()


reader = ResultReader()
