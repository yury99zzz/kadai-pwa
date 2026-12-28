"""小テストの導線（spec「将来の拡張 7」）：ログイン済みの直リンクと、受験前の条件。

- 受験は始めない。読み取りと、直リンクの発行だけ
- 直リンク・トークンは保存もログ出力もしない。応答は no-store
- 行き先は DB の課題のURL（CANVAS_BASE_URL 配下）だけ。ユーザーからURLを受け取らない
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from ..canvas import new_quizzes
from ..canvas.urls import assignment_url
from ..canvas.client import CanvasAuthError, CanvasError
from ..config import get_settings
from ..db import get_db, SessionLocal
from ..jobs.member_sync import invalidate
from ..jobs.sync import user_source
from ..models import Assignment, AssignmentSource, CanvasLinkCourse, QuizResultSnapshot, User, UserCourse
from ..schemas import CanvasOpenOut, QuizInfoOut, QuizLaunchOut
from ..security import RateLimiter
from .deps import get_current_user
from .submit import _client_factory, _own_token
from ..quiz_answers import shared_catalog
from ..quiz_responses import build_detail, build_summary, suggested_answers, verified_answers
from ..jobs.quiz_results import run_quiz_results_job

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/assignments", tags=["quiz"])
quiz_refresh_limiter = RateLimiter(max_calls=4)


@router.post("/{assignment_id}/quiz-answers/refresh")
async def refresh_quiz_answers(assignment_id: str, request: Request, response: Response,
                              db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    settings = get_settings()
    if not settings.quiz_sharing_enabled:
        raise HTTPException(status_code=404, detail="正答共有は無効です")
    assignment = _own_assignment(db, user, assignment_id)
    _require_enrollment(db, user, assignment)
    if assignment.quiz_kind not in ("new", "classic"):
        raise HTTPException(status_code=404, detail="小テストではありません")
    quiz_refresh_limiter.check(f"user:{user.id}")
    response.headers["Cache-Control"] = "no-store"
    # 監視と同じ読み取り専用経路でCanvasを再確認。今回は確認できなかった古い結果を混ぜない。
    factory = getattr(request.app.state, "session_factory", SessionLocal)
    return await run_quiz_results_job(factory, settings=settings, assignment_id=assignment_id)


@router.get("/{assignment_id}/quiz-answers")
def quiz_answers(assignment_id: str, response: Response, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    if not get_settings().quiz_sharing_enabled:
        raise HTTPException(status_code=404, detail="正答共有は無効です")
    assignment = _own_assignment(db, user, assignment_id)
    _require_enrollment(db, user, assignment)
    if assignment.quiz_kind not in ("new", "classic"):
        raise HTTPException(status_code=404, detail="小テストではありません")
    response.headers["Cache-Control"] = "no-store"
    return shared_catalog(db, assignment_id, datetime.now(timezone.utc))


def _require_enrollment(db: Session, user: User, assignment: Assignment) -> None:
    # 名前と得点が出るので、Canvas との連携で受講を確かめられた人だけ（コースを選ぶだけでは見られない）
    # 終わったQのコースは Canvas の受講一覧から消えることがあるので、本人の課題・結果の記録があればそれでもよい
    if not (
        user.is_admin
        or db.get(CanvasLinkCourse, (user.id, assignment.course_id))
        or db.get(AssignmentSource, (assignment.id, user_source(user.id)))
        or db.get(QuizResultSnapshot, (user.id, assignment.id))
    ):
        raise HTTPException(status_code=403, detail="Canvasと連携して、受講を確認できた人だけが見られます")


def _responses_gate(db: Session, user: User, assignment_id: str, response: Response, kinds=("new", "classic")) -> None:
    settings = get_settings()
    if not (settings.quiz_sharing_enabled and settings.quiz_answer_sharing_enabled):
        raise HTTPException(status_code=404, detail="みんなの回答は無効です")
    assignment = _own_assignment(db, user, assignment_id)
    _require_enrollment(db, user, assignment)
    if assignment.quiz_kind not in kinds:
        raise HTTPException(status_code=404, detail="小テストではありません")
    response.headers["Cache-Control"] = "no-store"


def _responses_ctx(db: Session, user: User, assignment_id: str, response: Response):
    _responses_gate(db, user, assignment_id, response)
    return shared_catalog(db, assignment_id, datetime.now(timezone.utc))["answers"]


@router.get("/{assignment_id}/quiz-responses/verified")
def quiz_verified_answers(assignment_id: str, response: Response, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    """設問全体が正解と採点された回答（氏名なし）。クラシックの一括入力用。DBのみ参照。"""
    _responses_gate(db, user, assignment_id, response, kinds=("classic",))
    return verified_answers(db, assignment_id)


@router.get("/{assignment_id}/quiz-responses/suggested")
def quiz_suggested_answers(assignment_id: str, response: Response, db: Session = Depends(get_db),
                           user: User = Depends(get_current_user)):
    """一括入力の材料。正解と採点された回答、なければ多数派（氏名なし）。DBのみ参照。"""
    _responses_gate(db, user, assignment_id, response)
    return suggested_answers(db, assignment_id)


@router.get("/{assignment_id}/quiz-responses")
def quiz_responses(assignment_id: str, response: Response, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    """みんなの回答の集計（氏名なし）。DBのみ参照。"""
    return build_summary(db, assignment_id, _responses_ctx(db, user, assignment_id, response))


@router.get("/{assignment_id}/quiz-responses/detail")
def quiz_responses_detail(assignment_id: str, response: Response, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    """誰がどう答えたか（氏名つき・得点つき）。連携済みメンバー同士の共有（spec「小テストの回答共有」）。"""
    return build_detail(db, assignment_id, user.id, _responses_ctx(db, user, assignment_id, response))

# 直リンクの発行は1分に20回まで。受験前の条件は30回まで（Canvas への問い合わせが複数回になるため）
canvas_open_limiter = RateLimiter(max_calls=20)
quiz_info_limiter = RateLimiter(max_calls=30)
quiz_launch_limiter = RateLimiter(max_calls=10)

# 受験前の条件は1分間覚えておく（New Quizzes は Canvas への問い合わせが5回前後かかる）。失敗は30秒だけ
INFO_TTL_SEC = 60
INFO_FAIL_TTL_SEC = 30
INFO_CACHE_MAX = 500
_info_cache: dict[tuple[int, str], tuple[float, dict[str, Any], int]] = {}


def _own_assignment(db: Session, user: User, assignment_id: str) -> Assignment:
    """自分が選んだコースの課題だけ（ID を知っていれば誰でも見られる、をなくす）。"""
    a = db.get(Assignment, assignment_id)
    if a is None or a.deleted_at is not None:
        raise HTTPException(status_code=404, detail="課題が見つかりません")
    if db.get(UserCourse, {"user_id": user.id, "course_id": a.course_id}) is None:
        raise HTTPException(status_code=404, detail="課題が見つかりません")
    return a


def _no_token() -> HTTPException:
    return HTTPException(
        status_code=400, detail="Canvasとの連携が必要です（設定から連携できます）"
    )


@router.post("/{assignment_id}/canvas-open", response_model=CanvasOpenOut)
async def canvas_open(
    assignment_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CanvasOpenOut:
    """課題のページを、ログイン画面（SSO）を通らずに開ける直リンクを返す。"""
    canvas_open_limiter.check(f"user:{user.id}")
    settings = get_settings()
    assignment = _own_assignment(db, user, assignment_id)
    base = settings.canvas_base_url_clean
    target = assignment_url(assignment.html_url, assignment.course_id, assignment.id, base)
    if not base or not target:
        raise HTTPException(status_code=400, detail="この課題のCanvasのURLが分かりません")

    token, link = _own_token(db, user, settings)
    if token is None:
        await run_in_threadpool(db.commit)  # 復号できず切れた扱いにした時の記録
        raise _no_token()
    try:
        async with _client_factory(request)(base, token, priority=True) as client:
            url = await client.create_session_url(target)
    except CanvasAuthError:
        if link is not None:
            invalidate(link, "401：トークンが無効（直リンク発行時）")
            await run_in_threadpool(db.commit)
        raise HTTPException(status_code=400, detail="Canvasとの連携が切れています。設定から連携し直してください") from None
    except CanvasError as e:
        logger.warning("直リンクを発行できなかった: user_id=%s: %s", user.id, type(e).__name__)
        raise HTTPException(status_code=502, detail="Canvasのリンクを作れませんでした。通常のリンクで開いてください") from None

    response.headers["Cache-Control"] = "no-store"
    logger.info("直リンクを発行した: user_id=%s assignment=%s", user.id, assignment_id)  # URL は出さない
    return CanvasOpenOut(url=url)


def in_app_allowed(settings: Any, user: User) -> bool:
    """アプリ内で受ける機能を、この人が使えるか（止め弁が有効で、運用者限定の間は運用者だけ）。"""
    return bool(settings.quiz_in_app_enabled and (user.is_admin or not settings.quiz_in_app_admin_only))


def _with_in_app(info: dict[str, Any], user: User) -> QuizInfoOut:
    """条件に、アプリ内で受けられるかを付けて返す（使えない人・無効なら何も付けない）。"""
    out = dict(info)
    if in_app_allowed(get_settings(), user):
        if info.get("kind") == "classic":
            ok = bool(info.get("available") and info.get("reason") != "locked" and not info.get("time_limit_seconds")
                and info.get("access_code_required") is False and info.get("ip_restricted") is False and info.get("one_at_a_time") is False
                and info.get("classic_supported") is True)
            reason = None if ok else "この設定のクラシッククイズはCanvasで受けてください"
        else:
            ok, reason = new_quizzes.in_app_support(info)
        out["in_app"], out["in_app_reason"] = ok, reason
    return QuizInfoOut(**out)


def invalidate_quiz_info(assignment_id: str) -> None:
    for key in list(_info_cache):
        if key[1] == assignment_id:
            _info_cache.pop(key, None)


def _remember(key: tuple[int, str], info: dict[str, Any], ttl: int, version: int) -> None:
    if len(_info_cache) >= INFO_CACHE_MAX:
        now = time.monotonic()
        for k in [k for k, (until, _, _) in _info_cache.items() if until <= now]:
            _info_cache.pop(k, None)
        if len(_info_cache) >= INFO_CACHE_MAX:
            _info_cache.clear()
    _info_cache[key] = (time.monotonic() + ttl, info, version)


def forget_info(user_id: int, assignment_id: str) -> None:
    """受験の開始・提出で残り回数が変わった時に、覚えていた条件を捨てる。"""
    _info_cache.pop((user_id, assignment_id), None)


@router.get("/{assignment_id}/quiz-info", response_model=QuizInfoOut)
async def quiz_info(
    assignment_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    refresh: bool = False,
) -> QuizInfoOut:
    """小テストの受験前の条件（回数・制限時間・戻れるか・1問ずつか・アクセスコード・IP制限）。読み取りだけ。"""
    quiz_info_limiter.check(f"user:{user.id}")
    settings = get_settings()
    assignment = _own_assignment(db, user, assignment_id)
    kind = assignment.quiz_kind
    if kind not in ("new", "classic"):
        raise HTTPException(status_code=404, detail="小テストではありません")
    response.headers["Cache-Control"] = "no-store"

    key = (user.id, assignment_id)
    version = assignment.quiz_version
    points = (assignment.quiz_conditions or {}).get("points_possible")
    cached = None if refresh else _info_cache.get(key)
    if cached is not None and cached[0] > time.monotonic() and cached[2] == version:
        return _with_in_app(cached[1], user)

    token, link = _own_token(db, user, settings)
    if token is None:
        await run_in_threadpool(db.commit)
        return QuizInfoOut(**new_quizzes.unavailable(kind, "no_token"))

    prefix, _, canvas_id = assignment_id.partition(":")
    if not canvas_id.isdigit():
        return QuizInfoOut(**new_quizzes.unavailable(kind, "unavailable"))

    course_id, number = assignment.course_id, int(canvas_id)
    try:
        async with _client_factory(request)(settings.canvas_base_url_clean, token, priority=True) as client:
            if kind == "classic":
                quiz_id = number
                if prefix != "quiz":  # 課題として返ってくるクラシッククイズは、課題の詳細から quiz_id を取る
                    quiz_id = (await client.fetch_assignment_detail(course_id, number)).get("quiz_id")
                    if not isinstance(quiz_id, int):
                        return QuizInfoOut(**new_quizzes.unavailable(kind, "unavailable"))
                info = await new_quizzes.fetch_classic_info(client, course_id, quiz_id)
            else:
                info = await new_quizzes.fetch_new_info(
                    client, course_id, number, http=getattr(request.app.state, "quiz_http", None)
                )
    except CanvasAuthError:
        if link is not None:
            invalidate(link, "401：トークンが無効（小テストの条件の取得時）")
            await run_in_threadpool(db.commit)
        raise HTTPException(status_code=400, detail="Canvasとの連携が切れています。設定から連携し直してください") from None
    except CanvasError as e:
        # 条件が読めないだけ。画面は「Canvasで確認してください」を出す（ここでエラーにはしない）
        logger.warning("小テストの条件を読めなかった: user_id=%s assignment=%s: %s", user.id, assignment_id, type(e).__name__)
        info = new_quizzes.unavailable(kind, "unavailable")
        _remember(key, info, INFO_FAIL_TTL_SEC, version)
        return _with_in_app(info, user)

    # 公開前（locked）は短く。長く覚えると、公開時刻を過ぎても「まだ受けられない」と出続ける
    if info.get("points_possible") is None and isinstance(points, (int, float)):
        info["points_possible"] = points
    settled = info.get("available") and info.get("reason") != "locked"
    _remember(key, info, INFO_TTL_SEC if settled else INFO_FAIL_TTL_SEC, version)
    return _with_in_app(info, user)


@router.post("/{assignment_id}/quiz-launch", response_model=QuizLaunchOut)
async def quiz_launch(
    assignment_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> QuizLaunchOut:
    """アプリ内で受けるための起動情報（LTI のトークンと受験セッションのID）を返す。受験は始めない。

    Canvas に触る部分（起動 → jwts → native/launch）だけをここで行い、以降は画面から直接クイズのAPIを呼ぶ
    （クイズ側から見る IP が本人の IP になる）。トークンは保存もログ出力もしない。
    """
    settings = get_settings()
    if not in_app_allowed(settings, user):
        raise HTTPException(status_code=404, detail="この機能は無効です")
    quiz_launch_limiter.check(f"user:{user.id}")
    assignment = _own_assignment(db, user, assignment_id)
    if assignment.quiz_kind != "new":
        raise HTTPException(status_code=404, detail="New Quizzes の小テストではありません")
    prefix, _, canvas_id = assignment_id.partition(":")
    if prefix != "assignment" or not canvas_id.isdigit():
        raise HTTPException(status_code=404, detail="New Quizzes の小テストではありません")

    token, link = _own_token(db, user, settings)
    if token is None:
        await run_in_threadpool(db.commit)
        raise _no_token()
    response.headers["Cache-Control"] = "no-store"

    http = getattr(request.app.state, "quiz_http", None)
    own = http is None
    http = http or httpx.AsyncClient(timeout=new_quizzes.TIMEOUT)
    try:
        async with _client_factory(request)(settings.canvas_base_url_clean, token, priority=True) as client:
            launch = await new_quizzes.launch_new_quizzes(client, assignment.course_id, int(canvas_id), http=http)
    except new_quizzes.QuizLocked:
        raise HTTPException(status_code=409, detail="まだ受けられない時期（または期間外）です") from None
    except CanvasAuthError:
        if link is not None:
            invalidate(link, "401：トークンが無効（小テストの起動時）")
            await run_in_threadpool(db.commit)
        raise HTTPException(status_code=400, detail="Canvasとの連携が切れています。設定から連携し直してください") from None
    except CanvasError as e:
        logger.warning("小テストを起動できなかった: user_id=%s assignment=%s: %s", user.id, assignment_id, type(e).__name__)
        raise HTTPException(status_code=502, detail="小テストを起動できませんでした。Canvasで受けてください") from None
    finally:
        if own:
            await http.aclose()

    logger.info("小テストの起動情報を発行した: user_id=%s assignment=%s", user.id, assignment_id)  # トークンは出さない
    return QuizLaunchOut(
        lti_origin=launch["lti_origin"],
        access_token=launch["access_token"],
        account_uuid=launch["account_uuid"],
        participant_session_id=launch["participant_session_id"],
    )
