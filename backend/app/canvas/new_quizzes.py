"""小テスト（New Quizzes・クラシッククイズ）の受験前の条件を、読み取りだけで取る。

調査の根拠: docs/reference/new-quizzes-api/taking-flow.md（読み取りのみ。受験開始・提出はしない）。

New Quizzes は公開APIがないので、Canvas の画面と同じ手順で読む:
  1. GET  /api/v1/courses/:cid/external_tools/sessionless_launch?launch_type=assessment&assignment_id=…
       → 起動URL。ロック中・期間外は 403（= 詳細は読めない）
  2. 起動URLを辿り、起動ページの ENV.NEW_QUIZZES（LTI の起動パラメータと署名）を取り出す
  3. POST /api/v1/jwts → POST {quiz-lti}/api/native/launch（トークンの発行。提出は発生しない）
  4. GET  {quiz-lti}/api/participant_sessions/:psid と GET {quiz-api}/api/quiz_sessions/:qid

- トークン・起動URL・署名は、返す値にもログにも入れない
- 呼び先のホストは https の *.instructure.com だけ（Canvas が返した URL を、そのままの呼び先にしない）
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from .client import CanvasClient, CanvasError, CanvasForbidden, CanvasNotFound, parse_dt

logger = logging.getLogger(__name__)

ALLOWED_HOST_SUFFIX = ".instructure.com"
TIMEOUT = 30.0


def allowed_origin(url: str) -> str:
    """呼び先として許可する origin を返す（https の *.instructure.com だけ）。違えば CanvasError。"""
    p = urlsplit(url)
    host = (p.hostname or "").lower()
    if p.scheme != "https" or not host.endswith(ALLOWED_HOST_SUFFIX):
        raise CanvasError("呼び先が許可されていないホスト")
    return f"https://{p.netloc.lower()}"


def parse_launch_env(html: str) -> tuple[dict[str, Any], str]:
    """起動ページの HTML から ENV.NEW_QUIZZES と ACCOUNT_ID を取り出す。無ければ CanvasError。"""
    key = re.search(r'"NEW_QUIZZES"\s*:\s*', html)
    if key is None:
        raise CanvasError("起動ページに NEW_QUIZZES がない（New Quizzes ではない課題かもしれない）")
    try:
        nq, _ = json.JSONDecoder().raw_decode(html, key.end())
    except ValueError as e:
        raise CanvasError("NEW_QUIZZES を読めなかった") from e
    m = re.search(r'"ACCOUNT_ID"\s*:\s*"?(\d+)"?', html)
    if not isinstance(nq, dict) or not isinstance(nq.get("params"), dict) or not m:
        raise CanvasError("起動パラメータの形が想定と違う")
    return nq, m.group(1)


def _attempts(ps: dict[str, Any]) -> dict[str, Any]:
    session = ps.get("participant_session") or {}
    ma = ps.get("multiple_attempts") or session.get("multiple_attempts") or {}
    max_attempts = ps.get("max_attempts")
    completed = ps.get("completed_attempt_count")
    # 複数回受験が無効なら1回だけ。有効で回数制限なしなら無制限
    unlimited = bool(ma.get("enabled")) and ma.get("is_attempt_limited") is False
    if unlimited:
        remaining = None
    elif isinstance(max_attempts, int) and isinstance(completed, int):
        remaining = max(0, max_attempts - completed)
    else:
        remaining = None
    return {
        "unlimited": unlimited,
        "max": None if unlimited else max_attempts,
        "completed": completed,
        "remaining": remaining,
        "cooling_seconds": ma.get("cooling_period_seconds") if ma.get("cooling_period") else None,
    }


def normalize_new(ps: dict[str, Any], quiz_session: dict[str, Any], participant_params: dict[str, Any] | None) -> dict[str, Any]:
    """New Quizzes の応答（participant_sessions と quiz_sessions）から、画面に出す条件を作る。"""
    quiz = quiz_session.get("quiz") or {}
    session = ps.get("participant_session") or {}
    pp = participant_params or {}
    has_limit = bool(quiz.get("has_time_limit"))
    return {
        "kind": "new",
        "available": True,
        "reason": None,
        "unlock_at": parse_dt(pp.get("unlock_at")),
        "lock_at": parse_dt(pp.get("lock_at") or session.get("lock_at")),
        "due_at": parse_dt(pp.get("due_at") or quiz_session.get("due_at")),
        "status": session.get("status"),
        "quiz_type": quiz.get("quiz_type"),
        "points_possible": None,
        "question_count": quiz.get("quiz_entries_count"),
        "attempts": _attempts(ps),
        "time_limit_seconds": quiz.get("session_time_limit_in_seconds") if has_limit else None,
        "allow_backtracking": quiz.get("allow_backtracking"),
        "one_at_a_time": quiz.get("one_at_a_time_type") == "question",
        "access_code_required": quiz.get("require_student_access_code"),
        # IP 制限は有無だけ。サーバーから見た「許可されているか」は本人の端末の IP とは別なので出さない
        "ip_restricted": quiz.get("filter_ip_address"),
        "multiple_session_detection": quiz.get("detect_multiple_sessions"),
    }


def normalize_classic(detail: dict[str, Any], submission: dict[str, Any] | None) -> dict[str, Any]:
    """クラシッククイズの詳細（GET /courses/:cid/quizzes/:qid）と自分の受験状況から、画面に出す条件を作る。"""
    from .classic_quizzes import supported
    allowed = detail.get("allowed_attempts")
    unlimited = allowed == -1
    completed = None
    remaining = None
    if submission:
        completed = submission.get("attempt")
        # 受験中の attempt は今回の番号。提出済み回数には含めない。
        if submission.get("workflow_state") == "untaken" and isinstance(completed, int):
            completed = max(0, completed - 1)
        left = submission.get("attempts_left")
        if isinstance(left, int) and left >= 0:
            remaining = left
    if remaining is None and not unlimited and isinstance(allowed, int) and allowed > 0:
        remaining = max(0, allowed - (completed or 0))
    time_limit = detail.get("time_limit")  # 分
    ip_filter = detail.get("ip_filter")
    return {
        "kind": "classic",
        "classic_supported": supported(detail),
        "available": True,
        "reason": "locked" if detail.get("locked_for_user") else None,
        "unlock_at": parse_dt(detail.get("unlock_at")),
        "lock_at": parse_dt(detail.get("lock_at")),
        "due_at": parse_dt(detail.get("due_at")),
        "status": (submission or {}).get("workflow_state"),
        "quiz_type": detail.get("quiz_type"),
        "points_possible": detail.get("points_possible"),
        "question_count": detail.get("question_count"),
        "attempts": {
            "unlimited": unlimited,
            "max": None if unlimited else (allowed if isinstance(allowed, int) and allowed > 0 else None),
            "completed": completed,
            "remaining": None if unlimited else remaining,
            "cooling_seconds": None,
        },
        "time_limit_seconds": int(time_limit) * 60 if isinstance(time_limit, (int, float)) and time_limit > 0 else None,
        "allow_backtracking": not detail.get("cant_go_back") if detail.get("one_question_at_a_time") else True,
        "one_at_a_time": bool(detail.get("one_question_at_a_time")),
        "access_code_required": bool(detail.get("has_access_code")),
        "ip_restricted": bool(ip_filter) if "ip_filter" in detail else None,
        "multiple_session_detection": None,
    }


def in_app_support(info: dict[str, Any]) -> tuple[bool, str | None]:
    """アプリ内で受けられる小テストか（spec「将来の拡張7」の v1 の範囲）。理由は画面に出す文言。

    実測した設定だけを対象にする: New Quizzes で、時間制限・アクセスコード・IP制限・複数セッション検出がなく、
    「1問ずつで戻れない」ではないもの。条件が読めていない（None）ものは受けられない扱い。
    """
    if info.get("kind") != "new":
        return False, "クラシッククイズはCanvasで受けてください"
    if not info.get("available"):
        return False, None
    if info.get("time_limit_seconds"):
        return False, "制限時間のある小テストは、アプリではまだ受けられません（Canvasで受けてください）"
    if info.get("access_code_required") is not False:
        return False, "アクセスコードのある（または確認できない）小テストは、アプリではまだ受けられません"
    if info.get("ip_restricted") is not False:
        return False, "IPアドレスの制限のある（または確認できない）小テストは、アプリではまだ受けられません"
    if info.get("multiple_session_detection") is not False:
        return False, "複数端末での受験を検出する（または確認できない）小テストは、アプリではまだ受けられません"
    if info.get("one_at_a_time") and info.get("allow_backtracking") is not True:
        return False, "1問ずつで前の問題へ戻れない小テストは、アプリではまだ受けられません"
    return True, None


def unavailable(kind: str, reason: str) -> dict[str, Any]:
    """条件を読めなかった時の応答（画面は「Canvasで確認してください」を出す）。"""
    return {"kind": kind, "available": False, "reason": reason}


async def fetch_classic_info(client: CanvasClient, course_id: int, quiz_id: int) -> dict[str, Any]:
    detail = await client.fetch_quiz_detail(course_id, quiz_id)
    try:
        submission = await client.fetch_classic_quiz_submission(course_id, quiz_id)
    except (CanvasForbidden, CanvasNotFound):
        submission = None
    return normalize_classic(detail, submission)


class QuizLocked(Exception):
    """起動できない（ロック中・期間外）。"""


class QuizUnavailable(CanvasError):
    """起動URLが返らないなど、この課題では起動できない。"""


async def launch_new_quizzes(
    client: CanvasClient, course_id: int, assignment_id: int, *, http: httpx.AsyncClient
) -> dict[str, Any]:
    """New Quizzes の LTI を起動して、受験用のトークンを得る（受験は始めない。提出は発生しない）。

    戻り値: lti_origin・access_token（2時間）・account_uuid（X-Domain）・participant_session_id・participant_params
    ロック中・期間外は QuizLocked、起動ページが想定と違えば CanvasError。
    """
    try:
        res = await client._get(
            f"/api/v1/courses/{course_id}/external_tools/sessionless_launch",
            {"launch_type": "assessment", "assignment_id": assignment_id},
        )
    except (CanvasForbidden, CanvasNotFound):
        raise QuizLocked from None  # 提出権限がない＝ロック中・期間外
    body = res.json()
    launch_url = body.get("url") if isinstance(body, dict) else None
    if not isinstance(launch_url, str):
        raise QuizUnavailable("起動URLが返らなかった")

    html = await client.fetch_launch_page(launch_url)
    nq, account_id = parse_launch_env(html)
    params = nq["params"]
    lti_origin = allowed_origin(str(params.get("backend_url", "")))

    jwt_res = await client._post(
        "/api/v1/jwts",
        data={
            "canvas_audience": "false",
            "workflows[]": "new_quizzes_native_launch",
            "context_id": account_id,
            "context_type": "account",
        },
    )
    jwt = (jwt_res.json() or {}).get("token")
    if not isinstance(jwt, str):
        raise CanvasError("jwts の応答にトークンがない")

    guid = str(params.get("tool_consumer_instance_guid") or "").split(":")[0]
    try:
        r = await http.post(
            f"{lti_origin}/api/native/launch",
            headers={"Authorization": f"Bearer {jwt}", "X-Domain": guid, "Accept": "application/json"},
            json={"params": params, "signature": nq.get("signature")},
        )
    except httpx.HTTPError as e:
        raise CanvasError(f"通信に失敗した: {type(e).__name__}") from e
    if r.status_code != 200:
        raise CanvasError(f"native/launch が {r.status_code}")
    nl = r.json()
    entry = nl.get("entry_path") or {}
    psid = entry.get("resourceId")
    token = nl.get("access_token")
    account_uuid = (nl.get("current_user") or {}).get("account_uuid") or ""
    if not psid or not isinstance(token, str) or not account_uuid:
        raise CanvasError("native/launch の応答の形が想定と違う")
    return {
        "lti_origin": lti_origin,
        "access_token": token,
        "account_uuid": account_uuid,
        "participant_session_id": str(psid),
        "participant_params": nl.get("participant_params"),
    }


async def fetch_new_info(
    client: CanvasClient, course_id: int, assignment_id: int, *, http: httpx.AsyncClient | None = None
) -> dict[str, Any]:
    """New Quizzes の条件。ロック中などで起動できない時は available=False（reason=locked）。"""
    own = http is None
    http = http or httpx.AsyncClient(timeout=TIMEOUT)
    try:
        try:
            launch = await launch_new_quizzes(client, course_id, assignment_id, http=http)
        except QuizLocked:
            return unavailable("new", "locked")
        except QuizUnavailable:
            return unavailable("new", "unavailable")
        headers = {
            "Authorization": f"Bearer {launch['access_token']}",
            "X-Domain": launch["account_uuid"],
            "Accept": "application/json",
        }
        r = await http.get(f"{launch['lti_origin']}/api/participant_sessions/{launch['participant_session_id']}", headers=headers)
        if r.status_code != 200:
            # まだ一度も受験していない課題など、受験セッションがない場合の挙動は未確認
            return unavailable("new", "unavailable")
        ps = r.json()
        quiz_origin = allowed_origin(str(ps.get("host", "")))
        r = await http.get(
            f"{quiz_origin}/api/quiz_sessions/{ps.get('quiz_api_quiz_session_id')}",
            headers={"Authorization": str(ps.get("token")), "AuthType": "Signature", "Accept": "application/json"},
        )
        if r.status_code != 200:
            return unavailable("new", "unavailable")
        return normalize_new(ps, r.json(), launch["participant_params"])
    except httpx.HTTPError as e:
        raise CanvasError(f"通信に失敗した: {type(e).__name__}") from e
    finally:
        if own:
            await http.aclose()
