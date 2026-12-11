"""ポータルへの問い合わせ。読むだけ（申請・登録・送信・削除・コメントの画面は開かない）。

- リクエストは 1 つずつ、間隔を空ける（interval 秒）
- ID・パスワードはログ・例外の文言に出さない
- 画面の合図（timestamp）は、直前に開いた画面のフォームから取って送る（docs/portal_analysis.md）
"""

from __future__ import annotations

import logging
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from . import parse

logger = logging.getLogger(__name__)

USER_AGENT = "kadai-pwa-portal-reader/1.0"
TIMEOUT = httpx.Timeout(30.0, connect=15.0)
# 添付ファイル 1 つの上限。超えるものは保存しない（名前だけ出す）
MAX_FILE_BYTES = 30 * 1024 * 1024
# 教務掲示一覧は 1 ページ 10 件（件数の選択は効かない）。念のための上限
MAX_KKIR_PAGES = 60


class PortalError(Exception):
    """ポータルが使えない（通信の失敗・エラー画面・作りの変更）。"""


class PortalAuthError(PortalError):
    """ログインできない（ID・パスワードの誤り、ロックなど）。繰り返すとロックの恐れがあるので止める。"""


def portal_ssl_context() -> ssl.SSLContext:
    """ポータル用の TLS 設定。証明書の確認はふつうどおり行う。

    ポータル（2026-12 時点）は TLS1.2 の AES256-SHA しか受け付けず、Python の既定の暗号の一覧には
    入っていないため「insufficient security」で断られる。OpenSSL の既定の一覧（DEFAULT）に戻すと通る。
    """
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.set_ciphers("DEFAULT")
    return ctx


@dataclass
class FetchedFile:
    content: bytes
    filename: str | None


def _same_title(title: str) -> str:
    return title.replace("[重要]", "").replace(" ", "")


class PortalClient:
    def __init__(
        self,
        base_url: str,
        user_id: str,
        password: str,
        *,
        interval: float = 1.5,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._base = base_url.rstrip("/") + "/"
        self._user_id = user_id
        self._password = password
        self._interval = interval
        self._sleep = sleep
        self._last = 0.0
        self.requests = 0
        self._http = httpx.Client(
            base_url=self._base,
            timeout=TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "ja"},
            transport=transport,
            verify=portal_ssl_context(),
        )

    # ---- 基本 ----

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "PortalClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        try:
            self.logout()
        finally:
            self.close()

    def _wait(self) -> None:
        if self._last:
            gap = self._interval - (time.monotonic() - self._last)
            if gap > 0:
                self._sleep(gap)
        self._last = time.monotonic()

    def _request(self, method: str, path: str, data: list[tuple[str, str]] | None = None) -> httpx.Response:
        self._wait()
        self.requests += 1
        try:
            if method == "GET":
                res = self._http.get(path)
            else:
                # 同じ名前の欄が並ぶ（チェックボックス）ので、自分で URL エンコードして送る
                res = self._http.post(
                    path,
                    content=urlencode(data or [], encoding="utf-8"),
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
        except httpx.HTTPError as e:
            raise PortalError(f"通信に失敗: {type(e).__name__}") from None
        if res.status_code >= 400:
            raise PortalError(f"HTTP {res.status_code}: {path.split('?')[0]}")
        return res

    def _page(self, method: str, path: str, data: list[tuple[str, str]] | None = None) -> str:
        html = self._request(method, path, data).text
        if parse.is_login_page(html) and not path.startswith("login.do"):
            raise PortalError("ログインが切れた")
        if parse.is_error_page(html):
            raise PortalError(f"エラー画面: {path.split('?')[0]}")
        return html

    # ---- ログイン ----

    def login(self) -> None:
        top = self._request("GET", "top.do").text
        if parse.is_logged_in(top):
            return
        if not parse.is_login_page(top):
            raise PortalError("ログイン画面が見つからない")
        res = self._request(
            "POST",
            "login.do",
            [("buttonName", "login"), ("lang", "1"), ("userId", self._user_id), ("password", self._password)],
        )
        if not parse.is_logged_in(res.text):
            raise PortalAuthError("ログインできませんでした（ID・パスワードを確かめてください）")

    def logout(self) -> None:
        try:
            self._request("POST", "logout.do", [])
        except PortalError:
            pass

    # ---- 教務掲示一覧（学部全体の休講・補講・時間割変更） ----

    def kkir_all(
        self,
        want_detail: Callable[[parse.KkirRow], bool],
    ) -> tuple[list[parse.KkirRow], dict[str, parse.KkirDetail], int]:
        """全ページの行と、want_detail が真の行の詳細を返す → (行, key → 詳細, 全体の件数)。

        「自分に関連のある時間割のみ」を外して検索する（学部全体）。詳細は今のページの番号で開くので、
        ページごとに「詳細 → 一覧へ戻る」を繰り返す。
        """
        html = self._page("GET", "prtlkkir.do?clearAccessData=true&contenam=prtlkkir&kjnmnNo=142")
        fields = parse.form_fields(html, "prtlkkir")
        fields = parse.replace_fields(
            fields,
            drop=("values(msgsyucds)", "value(keijijyoken)", "value(pageCount)", "value(maxCount)", "maxDispListCount"),
            set_={"buttonName": "searchMessgList"},
            add=[("values(msgsyucds)", "11"), ("values(msgsyucds)", "12"), ("values(msgsyucds)", "13")],
        )
        html = self._page("POST", "prtlkkir.do", fields)
        rows_all: list[parse.KkirRow] = []
        details: dict[str, parse.KkirDetail] = {}
        page = 1
        total = 0
        while True:
            rows, total = parse.parse_kkir_list(html)
            opened = False
            for r in rows:
                if want_detail(r) and r.key not in details:
                    opened = True
                    detail_html = self._page("GET", f"prtlkkir.do?buttonName=selectMessg&messgIndex={r.index}")
                    try:
                        details[r.key] = parse.parse_kkir_detail(detail_html)
                    except parse.PortalLayoutError as e:
                        logger.warning("ポータルの掲示の詳細を読めない: %s", e)
            rows_all.extend(rows)
            if len(rows_all) >= total or not rows or page >= MAX_KKIR_PAGES:
                break
            if opened:
                # 詳細を開いた後は一覧へ戻ってから次のページへ（フォームの合図を取り直す）
                html = self._page("GET", "prtlkkir.do?buttonName=backJikanList&init=")
            page += 1
            fields = parse.replace_fields(
                parse.form_fields(html, "prtlkkir"),
                drop=("value(pageCount)", "value(maxCount)", "maxDispListCount"),
                add=[("sortMessgList", "dummy"), ("value(pageCount)", str(page)), ("value(maxCount)", "10")],
            )
            html = self._page("POST", "prtlkkir.do", fields)
        return rows_all, details, total

    # ---- メッセージ受信一覧（大学からのお知らせ） ----

    def messages(
        self,
        want_detail: Callable[[parse.MessageRow], bool],
        max_details: int,
    ) -> tuple[list[parse.MessageRow], dict[int, tuple[parse.MessageDetail, list[FetchedFile | None]]]]:
        """新しい順の 100 件と、want_detail が真のものの詳細（添付ファイルの中身つき）。

        詳細を開くとポータル上で既読になる（運用者本人のアカウント）。削除・既読/未読の切り替えは使わない。
        """
        html = self._page("GET", "wbasmgjr.do?clearAccessData=true&contenam=wbasmgjr&kjnmnNo=90")
        fields = parse.replace_fields(
            parse.form_fields(html, "wbasmgjr"),
            drop=("value(pageCount)", "value(maxCount)", "maxDispListCount"),
            add=[("changeStateList", "dummy"), ("value(pageCount)", "1"), ("value(maxCount)", "100")],
        )
        html = self._page("POST", "wbasmgjr.do", fields)
        rows, _total = parse.parse_message_list(html)
        out: dict[int, tuple[parse.MessageDetail, list[FetchedFile | None]]] = {}
        for r in rows:
            if len(out) >= max_details:
                break
            if not want_detail(r):
                continue
            fields = parse.replace_fields(
                parse.form_fields(html, "wbasmgjr"),
                set_={"buttonName": "selectDetail", "value(selectDetailIndex)": str(r.index)},
            )
            detail_html = self._page("POST", "wbasmgjr.do", fields)
            try:
                detail = parse.parse_message_detail(detail_html)
            except parse.PortalLayoutError as e:
                logger.warning("ポータルのお知らせの詳細を読めない: %s", e)
                detail = None
            if detail is not None:
                if _same_title(detail.title) != _same_title(r.title):
                    # 一覧と詳細が食い違う（番号がずれた）。取り違えを避けて捨てる
                    raise PortalError("お知らせの一覧と詳細が合わない")
                files = [self.file(a.session_file_id) for a in detail.attachments]
                out[r.msg_id] = (detail, files)
            # 一覧へ戻る（同じページ・同じ並びのまま戻る）
            back = parse.replace_fields(parse.form_fields(detail_html, "wbasmgjr"), set_={"buttonName": "changeStateList"})
            html = self._page("POST", "wbasmgjr.do", back)
        return rows, out

    def file(self, session_file_id: str) -> FetchedFile | None:
        """添付ファイル。大きすぎるもの・取れないものは None。"""
        try:
            res = self._request("GET", f"filedownload.do?sessionFileId={session_file_id}")
        except PortalError as e:
            logger.warning("ポータルの添付ファイルを取れない: %s", e)
            return None
        ctype = res.headers.get("content-type", "")
        if "text/html" in ctype or len(res.content) > MAX_FILE_BYTES or not res.content:
            return None
        return FetchedFile(res.content, parse.attachment_filename(res.headers.get("content-disposition")))
