"""Canvas API の呼び出し（spec「Canvas連携仕様」）。

守ること:
  - リクエストは同時に送らず、必ず1つずつ順番に送る
  - 制限（403 の Rate Limit Exceeded / 429）やサーバーエラーでは、次の取得までの
    間隔を2倍ずつ延ばす（最大10分）。成功したら元に戻す
  - 401 はトークン無効。運用者に警告して取得を止める
"""

from __future__ import annotations

import logging
import re
from urllib.parse import quote, urlsplit
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx

from ..locks import canvas_request_lock

logger = logging.getLogger(__name__)

# 締切を持つ種類だけ扱う。announcement は due_at を持たないので除く
SUPPORTED_PLANNABLE_TYPES = frozenset({"assignment", "quiz", "discussion_topic", "sub_assignment"})

MAX_PAGES = 50  # 暴走防止
_NEXT_LINK_RE = re.compile(r'<([^>]+)>\s*;\s*rel="?next"?')


class CanvasError(Exception):
    """取得に失敗した。間隔を延ばして次の回で再試行する。"""


class CanvasAuthError(CanvasError):
    """401。トークンが無効なので取得を止める。"""


class CanvasForbidden(CanvasError):
    """403（レート制限以外）。先生が公開していない資料・見る権限がないもの。"""


class CanvasNotFound(CanvasError):
    """404。受講していないコース・消えた課題など。"""


class CanvasRateLimited(CanvasError):
    """403 の Rate Limit Exceeded または 429。"""


class CanvasBadRequest(CanvasError):
    """400。値が受け付けられなかった（トークンの期限が「今から30日以内」を超えた時など）。"""


@dataclass(frozen=True)
class PlannerItem:
    """Planner から取れる課題1件。説明文と unlock_at はここには入らない。"""

    assignment_id: str  # "assignment:162549" の形
    canvas_id: int
    type: str
    course_id: int
    title: str
    due_at: datetime | None
    html_url: str | None
    canvas_updated_at: datetime | None
    submitted: bool
    # 採点結果が公開された（graded かつ posted_at あり）・先生のコメントあり・再提出の依頼
    graded: bool = False
    has_feedback: bool = False
    redo_request: bool = False


def parse_dt(value: str | None) -> datetime | None:
    """Canvas の ISO8601 を UTC の datetime にする。"""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        logger.warning("日時として読めなかった: %r", value)
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def next_link(link_header: str | None) -> str | None:
    """Link ヘッダから rel="next" の URL を取り出す。"""
    if not link_header:
        return None
    for part in link_header.split(","):
        m = _NEXT_LINK_RE.search(part)
        if m:
            return m.group(1)
    return None


def token_hint(token: str) -> str | None:
    """トークンの情報を Canvas に聞くためのヒント（「ID~先頭5文字」）。形が違えば None。"""
    prefix, sep, secret = token.partition("~")
    if not sep or not prefix.isdigit() or len(secret) < 5:
        return None
    return f"{prefix}~{secret[:5]}"


def make_assignment_id(plannable_type: str, canvas_id: int | str) -> str:
    """quiz と assignment で Canvas のIDが衝突するので種類を前に付ける。"""
    return f"{plannable_type}:{canvas_id}"


class CanvasClient:
    """Canvas への問い合わせ。1インスタンスを使い回し、呼び出しは直列にする。"""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        client: httpx.AsyncClient | None = None,
        timeout: float = 30.0,
        priority: bool = False,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None
        # 提出など、1分ごとの取得より先に通したいリクエスト
        self._priority = priority

    async def __aenter__(self) -> CanvasClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self

    async def __aexit__(self, *_exc: object) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def absolute_url(self, url: str | None) -> str | None:
        """Planner が返す "/courses/..." を絶対URLにする。"""
        if not url:
            return None
        if url.startswith("http://") or url.startswith("https://"):
            return url
        return f"{self.base_url}{url}"

    async def _get(self, url: str, params: Any = None) -> httpx.Response:
        return await self._request("GET", url, params=params)

    async def _post(self, url: str, data: Any = None) -> httpx.Response:
        return await self._request("POST", url, data=data)

    async def _request(
        self, method: str, url: str, *, params: Any = None, data: Any = None, json: Any = None
    ) -> httpx.Response:
        if self._client is None:
            raise RuntimeError("async with で使うこと")
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}
        if not url.startswith("http"):
            url = f"{self.base_url}{url}"

        # アプリ全体で同時に送らない。提出は優先して通す
        async with canvas_request_lock().hold(priority=self._priority):
            try:
                res = await self._client.request(
                    method, url, params=params, data=data, json=json, headers=headers
                )
            except httpx.HTTPError as e:
                raise CanvasError(f"通信に失敗した: {e}") from e

        if res.status_code == 401:
            # Canvas は「権限がない」（締切後のロック・受講していないコースなど）でも 401 を返す。
            # これをトークン無効と取り違えると、連携を切ったり取得を止めたりしてしまうので、
            # 本文が既知の権限制限を明示する場合だけ、トークン無効と区別する。
            if any(reason in res.text.lower() for reason in (
                "user not authorized",
                "cannot view questions due to quiz settings",
            )):
                raise CanvasForbidden(f"401（権限がない） {url}")
            raise CanvasAuthError("401 Unauthorized。Canvas トークンが無効")
        if res.status_code == 429 or (
            res.status_code == 403 and "rate limit" in res.text.lower()
        ):
            raise CanvasRateLimited(f"レート制限: {res.status_code}")
        if res.status_code == 403:
            raise CanvasForbidden(f"403 {url}")
        if res.status_code == 404:
            raise CanvasNotFound(f"404 {url}")
        if res.status_code == 400:
            raise CanvasBadRequest(f"400 {url}: {res.text[:200]}")
        if res.status_code >= 400:
            raise CanvasError(f"{res.status_code} {url}: {res.text[:200]}")
        return res

    async def _get_all_pages(self, path: str, params: Any = None) -> list[dict[str, Any]]:
        """Link ヘッダを追って全ページ取る。ページも1つずつ順番に。"""
        items: list[dict[str, Any]] = []
        url: str = path
        page_params = params
        for _ in range(MAX_PAGES):
            res = await self._get(url, page_params)
            body = res.json()
            if not isinstance(body, list):
                raise CanvasError(f"配列が返らなかった: {str(body)[:200]}")
            items.extend(body)
            nxt = next_link(res.headers.get("Link"))
            if not nxt:
                return items
            # next の URL にクエリが含まれるので params は渡さない
            url, page_params = nxt, None
        logger.warning("%s のページ送りが %d ページで打ち切られた", path, MAX_PAGES)
        return items

    async def fetch_planner_items(
        self, *, days_back: int = 1, course_ids: list[int] | None = None
    ) -> list[PlannerItem]:
        """課題を一括で取る。締切を持たない種類（announcement など）は捨てる。

        course_ids を渡すとそのコースだけに絞る（context_codes[]。日大の Canvas で効くことを
        2026-09-29 に確認）。運用者が受講していないコースの高速取得で使う。
        """
        start_date = (date.today() - timedelta(days=days_back)).isoformat()
        params: dict[str, Any] | list[tuple[str, Any]] = {"start_date": start_date, "per_page": 100}
        if course_ids:
            params = [("start_date", start_date), ("per_page", 100)] + [
                ("context_codes[]", f"course_{cid}") for cid in course_ids
            ]
        raw = await self._get_all_pages("/api/v1/planner/items", params)

        items: list[PlannerItem] = []
        for entry in raw:
            ptype = entry.get("plannable_type")
            course_id = entry.get("course_id")
            if ptype not in SUPPORTED_PLANNABLE_TYPES or not course_id:
                continue
            plannable = entry.get("plannable") or {}
            canvas_id = entry.get("plannable_id") or plannable.get("id")
            if canvas_id is None:
                continue
            submissions = entry.get("submissions")
            items.append(
                PlannerItem(
                    assignment_id=make_assignment_id(ptype, canvas_id),
                    canvas_id=int(canvas_id),
                    type=ptype,
                    course_id=int(course_id),
                    title=plannable.get("title") or plannable.get("name") or "(無題)",
                    due_at=parse_dt(plannable.get("due_at")),
                    html_url=self.absolute_url(entry.get("html_url") or plannable.get("html_url")),
                    canvas_updated_at=parse_dt(plannable.get("updated_at")),
                    submitted=bool(
                        isinstance(submissions, dict) and submissions.get("submitted")
                    ),
                    graded=bool(
                        isinstance(submissions, dict)
                        and submissions.get("graded")
                        and submissions.get("posted_at")
                    ),
                    has_feedback=bool(
                        isinstance(submissions, dict) and submissions.get("has_feedback")
                    ),
                    redo_request=bool(
                        isinstance(submissions, dict) and submissions.get("redo_request")
                    ),
                )
            )
        return items

    async def fetch_courses(self) -> list[dict[str, Any]]:
        """受講中のコース一覧。1時間ごとに取る。

        学期（term）の名前から年度と前学期・後学期を取るので include[]=term を付ける。
        """
        return await self._get_all_pages(
            "/api/v1/courses",
            {"enrollment_state": "active", "include[]": "term", "per_page": 100},
        )

    async def fetch_assignment_detail(self, course_id: int, canvas_id: int) -> dict[str, Any]:
        """説明文と公開日時（unlock_at）を取る。新規検出時と更新日時が変わった時だけ呼ぶ。"""
        res = await self._get(f"/api/v1/courses/{course_id}/assignments/{canvas_id}")
        body = res.json()
        if not isinstance(body, dict):
            raise CanvasError(f"オブジェクトが返らなかった: {str(body)[:200]}")
        return body

    async def fetch_quiz_detail(self, course_id: int, canvas_id: int) -> dict[str, Any]:
        """クイズの詳細。説明文は description、公開日時は unlock_at。"""
        res = await self._get(f"/api/v1/courses/{course_id}/quizzes/{canvas_id}")
        body = res.json()
        if not isinstance(body, dict):
            raise CanvasError(f"オブジェクトが返らなかった: {str(body)[:200]}")
        return body

    async def fetch_self(self) -> dict[str, Any]:
        """トークンの持ち主。メンバーが連携する時に、トークンが有効かを確かめるのに使う。"""
        res = await self._get("/api/v1/users/self")
        body = res.json()
        if not isinstance(body, dict) or "id" not in body:
            raise CanvasError("users/self の形が想定と違う")
        return body

    async def fetch_profile(self) -> dict[str, Any]:
        """トークンの持ち主自身の profile（sis_user_id・login_id・primary_email を含む）。

        users/self と違って自分の学籍番号などが入る。本人のトークンで自分の分を取るだけなので、
        Canvas 側の特別な権限（admin など）は不要
        """
        res = await self._get("/api/v1/users/self/profile")
        body = res.json()
        if not isinstance(body, dict) or "id" not in body:
            raise CanvasError("users/self/profile の形が想定と違う")
        return body

    async def fetch_token_info(self) -> dict[str, Any] | None:
        """このトークン自身の情報（expires_at など）。形が違う・見つからない時は None。"""
        hint = token_hint(self._token)
        if hint is None:
            return None
        try:
            res = await self._get(f"/api/v1/users/self/tokens/{quote(hint, safe='')}")
        except CanvasAuthError:
            raise
        except CanvasError:
            return None
        body = res.json()
        return body if isinstance(body, dict) else None

    async def extend_token_expiry(self, expires_at: datetime) -> dict[str, Any] | None:
        """このトークン自身の期限だけを書き換える（spec「期限の自動延長」）。

        送るのは token[expires_at] だけ。token[regenerate]（文字列の再発行）・purpose・scopes は送らない。
        再発行は旧トークンがすぐ無効になり、新しい文字列の保存に失敗すると連携が切れるため使わない。
        Canvas の上限は「更新した時点から30日以内」で、超えると 400（CanvasBadRequest）。
        401・403 はこのトークンでは更新できないという意味
        """
        hint = token_hint(self._token)
        if hint is None:
            return None
        utc = expires_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        res = await self._request(
            "PUT",
            f"/api/v1/users/self/tokens/{quote(hint, safe='')}",
            data={"token[expires_at]": utc},
        )
        body = res.json()
        return body if isinstance(body, dict) else None

    async def fetch_course_files(self, course_id: int) -> list[dict[str, Any]]:
        """コースの「ファイル」（授業資料）。先生が公開していなければ CanvasForbidden。"""
        return await self._get_all_pages(
            f"/api/v1/courses/{course_id}/files", {"per_page": 100}
        )

    async def fetch_course_modules(self, course_id: int) -> list[dict[str, Any]]:
        """コースのモジュール（講義ごとの資料の置き場所）と中の項目。

        授業の配布資料はモジュールにだけ置かれ、「ファイル」の一覧には出てこないことがある。
        項目が多いモジュールは items が省かれるので、その時は items_url から取る。
        """
        params = [("include[]", "items"), ("include[]", "content_details"), ("per_page", 50)]
        modules = await self._get_all_pages(f"/api/v1/courses/{course_id}/modules", params)
        for m in modules:
            if m.get("items") is None and m.get("items_url"):
                m["items"] = await self._get_all_pages(
                    m["items_url"], [("include[]", "content_details"), ("per_page", 100)]
                )
        return modules

    async def fetch_file(self, file_id: int) -> dict[str, Any]:
        """ファイル1つの情報（期限付きのダウンロード URL を含む）。"""
        res = await self._get(f"/api/v1/files/{file_id}")
        body = res.json()
        if not isinstance(body, dict):
            raise CanvasError("ファイルの形が想定と違う")
        return body

    async def create_session_url(self, return_to: str) -> str:
        """ログイン済みの直リンク（GET /login/session_token）。開くとログイン画面（SSO）を通らず return_to に着く。

        返る URL は、トークンを持つ人なら誰でもそのアカウントで入れるので、保存もログ出力もしない。
        1回限り・短時間で切れる。Canvas 以外のホストを返してきたら使わない
        """
        res = await self._get("/login/session_token", {"return_to": return_to})
        body = res.json()
        url = body.get("session_url") if isinstance(body, dict) else None
        if not isinstance(url, str) or not url:
            raise CanvasError("session_url が返らなかった")
        parts, base = urlsplit(url), urlsplit(self.base_url)
        if parts.scheme != "https" or parts.netloc.lower() != base.netloc.lower():
            raise CanvasError("session_url が Canvas のURLではない")
        return url

    async def fetch_classic_quiz_submission(self, course_id: int, quiz_id: int) -> dict[str, Any] | None:
        """クラシッククイズの自分の受験状況（attempt・attempts_left・kept_score など）。なければ None。"""
        try:
            res = await self._get(f"/api/v1/courses/{course_id}/quizzes/{quiz_id}/submission")
        except CanvasNotFound:
            return None
        body = res.json()
        subs = body.get("quiz_submissions") if isinstance(body, dict) else None
        return subs[0] if isinstance(subs, list) and subs and isinstance(subs[0], dict) else None

    async def fetch_launch_page(self, url: str) -> str:
        """起動URL（sessionless_launch）を辿って、最後に着いたページの HTML を返す。

        Canvas のホストの中だけを辿る。Canvas の錠の中で行い、Cookie は使い終わったらすぐ捨てる
        （この共有のクライアントに、ログインのセッションを残さない）
        """
        if self._client is None:
            raise RuntimeError("async with で使うこと")
        base_host = urlsplit(self.base_url).netloc.lower()
        if urlsplit(url).netloc.lower() != base_host:
            raise CanvasError("起動URLが Canvas のURLではない")
        async with canvas_request_lock().hold(priority=self._priority):
            self._client.cookies.clear()
            try:
                res = await self._client.get(url, headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True)
            except httpx.HTTPError as e:
                raise CanvasError(f"通信に失敗した: {e}") from e
            finally:
                self._client.cookies.clear()
        if urlsplit(str(res.url)).netloc.lower() != base_host:
            raise CanvasError("起動ページが Canvas のホストではない")
        if res.status_code >= 400:
            raise CanvasError(f"起動ページが {res.status_code}")
        return res.text

    async def fetch_my_submission(self, course_id: int, assignment_id: int) -> dict[str, Any]:
        """自分の提出（添付ファイル名・提出時刻・点数・コメント）。本人の分だけ。"""
        res = await self._get(
            f"/api/v1/courses/{course_id}/assignments/{assignment_id}/submissions/self",
            {"include[]": ["submission_comments"]},
        )
        body = res.json()
        if not isinstance(body, dict):
            raise CanvasError("提出の形が想定と違う")
        return body

    async def fetch_submission_data(self, course_id: int, assignment_id: int) -> list[dict[str, Any]]:
        """クイズ課題の自分の最新の試行の submission_data（設問ごとの本人の回答と正誤）。読み取りのみ。

        結果画面・問題一覧が非表示でも、この経路には本人の回答が入っている（2026-12-03 実測）。
        """
        res = await self._get(
            f"/api/v1/courses/{course_id}/assignments/{assignment_id}/submissions/self",
            {"include[]": ["submission_history"]},
        )
        body = res.json()
        history = body.get("submission_history") if isinstance(body, dict) else None
        if not isinstance(history, list):
            return []
        done = [h for h in history if isinstance(h, dict) and isinstance(h.get("submission_data"), list)
                and h.get("workflow_state") in ("complete", "graded", "submitted", "pending_review")]
        done.sort(key=lambda h: h.get("attempt") or 0)
        return done[-1]["submission_data"] if done else []

    async def upload_submission_file(
        self, course_id: int, assignment_id: int, name: str, data: bytes, content_type: str
    ) -> int:
        """提出用のファイルを Canvas にアップロードし、ファイルIDを返す（Canvas の3段階の手順）。

        1. 提出用のアップロード先を Canvas に聞く
        2. 返ってきた保存用サーバーにファイルを送る（Canvas の API ではないので錠を取らない。
           トークンも付けない）
        3. 保存用サーバーの応答からファイルIDを取る（確認用の URL が返った時は Canvas に聞く）
        """
        res = await self._post(
            f"/api/v1/courses/{course_id}/assignments/{assignment_id}/submissions/self/files",
            data={"name": name, "size": str(len(data)), "content_type": content_type},
        )
        body = res.json()
        upload_url = body.get("upload_url") if isinstance(body, dict) else None
        if not upload_url:
            raise CanvasError("アップロード先が返らなかった")
        params = body.get("upload_params") or {}

        if self._client is None:
            raise RuntimeError("async with で使うこと")
        try:
            up = await self._client.post(
                upload_url,
                data={k: str(v) for k, v in params.items()},
                files={"file": (name, data, content_type)},
                timeout=120.0,
            )
        except httpx.HTTPError as e:
            raise CanvasError(f"ファイルを送れなかった: {e}") from e
        if up.status_code >= 400:
            raise CanvasError(f"ファイルを送れなかった: {up.status_code}")

        # 3xx なら確認用の URL（Canvas）を、2xx でも location だけなら同じく Canvas に聞く
        location = up.headers.get("Location") if 300 <= up.status_code < 400 else None
        info: Any = None
        if location is None:
            try:
                info = up.json()
            except ValueError:
                info = None
            if isinstance(info, dict) and "id" not in info and info.get("location"):
                location = info["location"]
        if location is not None:
            info = (await self._get(location)).json()
        if not isinstance(info, dict) or "id" not in info:
            raise CanvasError("アップロードしたファイルのIDが分からなかった")
        return int(info["id"])

    async def submit_files(
        self, course_id: int, assignment_id: int, file_ids: list[int]
    ) -> dict[str, Any]:
        """アップロードしたファイルで課題を提出する。"""
        # 同じ名前の項目を並べる時は、値をリストにした dict で渡す
        # （httpx はタプルのリストをフォームではなく生の本文として扱ってしまう）
        data = {
            "submission[submission_type]": "online_upload",
            "submission[file_ids][]": [str(fid) for fid in file_ids],
        }
        res = await self._post(
            f"/api/v1/courses/{course_id}/assignments/{assignment_id}/submissions", data=data
        )
        body = res.json()
        if not isinstance(body, dict):
            raise CanvasError("提出の応答の形が想定と違う")
        return body

    async def fetch_quiz_conditions(self, course_id: int, classic: bool) -> tuple[list[dict], list[dict]]:
        path = f"/api/v1/courses/{course_id}"
        assignments = await self._get_all_pages(f"{path}/assignments", {"per_page": 100})
        quizzes = []
        if classic:
            try:
                quizzes = await self._get_all_pages(f"{path}/quizzes", {"per_page": 100})
            except (CanvasAuthError, CanvasRateLimited):
                raise
            except CanvasError as exc:
                logger.warning("クイズ一覧を取得できず課題のみ確認: course=%s %s", course_id, type(exc).__name__)
        return assignments, quizzes

    async def fetch_undated_items(self, course_id: int) -> list[PlannerItem]:
        """締切のない課題。Planner には締切のない課題が出てこないので、コースごとに取る。"""
        raw = await self._get_all_pages(
            f"/api/v1/courses/{course_id}/assignments",
            {"bucket": "undated", "include[]": "submission", "per_page": 100},
        )
        items: list[PlannerItem] = []
        for a in raw:
            if a.get("due_at") or a.get("published") is False or a.get("id") is None:
                continue
            # Planner と同じ ID の付け方にそろえる（quiz と discussion は別系列）
            if a.get("is_quiz_assignment") and a.get("quiz_id"):
                ptype, pid = "quiz", a["quiz_id"]
            elif isinstance(a.get("discussion_topic"), dict) and a["discussion_topic"].get("id"):
                ptype, pid = "discussion_topic", a["discussion_topic"]["id"]
            else:
                ptype, pid = "assignment", a["id"]
            sub = a.get("submission") or {}
            items.append(
                PlannerItem(
                    assignment_id=make_assignment_id(ptype, pid),
                    canvas_id=int(pid),
                    type=ptype,
                    course_id=course_id,
                    title=a.get("name") or "(無題)",
                    due_at=None,
                    html_url=self.absolute_url(a.get("html_url")),
                    canvas_updated_at=parse_dt(a.get("updated_at")),
                    submitted=bool(sub.get("submitted_at"))
                    or sub.get("workflow_state") in ("submitted", "graded"),
                )
            )
        return items
