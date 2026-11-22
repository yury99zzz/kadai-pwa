"""Google Sheets API の読み取り（学部時間割用）。読み取りのみ。1 日 1 回しか呼ばない。

認可は scripts/google_auth.py で 1 回だけ行い、取った更新トークンを .env に置く。
アクセストークンは更新トークンから作り、期限が切れるまでメモリに持つ。
トークンと認可コードはログに出さない。
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from urllib.parse import quote

import httpx

TOKEN_URL = "https://oauth2.googleapis.com/token"
SHEETS_URL = "https://sheets.googleapis.com/v4/spreadsheets"


class GoogleError(RuntimeError):
    """取得の失敗（一時的かもしれない）。メッセージにトークンは入れない。"""


class GoogleAuthError(GoogleError):
    """更新トークンが無効（取り消された・期限切れ）。再認可が必要。"""


@dataclass(frozen=True)
class SheetData:
    spreadsheet_title: str
    sheet_title: str
    values: list[list[str]]


def year_from_title(title: str) -> int | None:
    """「令和８年度時間割_学部」→ 2026。読めなければ None。"""
    t = unicodedata.normalize("NFKC", title)
    m = re.search(r"令和\s*(\d{1,2})\s*年度", t)
    if m:
        return 2018 + int(m.group(1))
    m = re.search(r"(20\d{2})\s*年度", t)
    return int(m.group(1)) if m else None


def _a1_quote(sheet_title: str) -> str:
    return "'" + sheet_title.replace("'", "''") + "'"


class SheetsClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        *,
        http: httpx.Client | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._http = http or httpx.Client(timeout=30)
        self._owns_http = http is None
        self._access_token: str | None = None
        self._expires_at = 0.0

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def _token(self) -> str:
        if self._access_token and time.monotonic() < self._expires_at - 60:
            return self._access_token
        try:
            r = self._http.post(
                TOKEN_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": self._refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        except httpx.HTTPError as e:
            raise GoogleError(f"Google に接続できない: {type(e).__name__}") from None
        if r.status_code in (400, 401):
            error = _error_name(r)
            if error in ("invalid_grant", "invalid_client", "unauthorized_client"):
                raise GoogleAuthError(f"更新トークンが使えない（{error}）。scripts/google_auth.py で取り直す")
        if r.status_code != 200:
            raise GoogleError(f"アクセストークンを取れない HTTP {r.status_code}")
        body = r.json()
        self._access_token = body["access_token"]
        self._expires_at = time.monotonic() + int(body.get("expires_in", 3600))
        return self._access_token

    def _get(self, url: str, params: dict[str, str]) -> dict:
        headers = {"Authorization": f"Bearer {self._token()}"}
        try:
            r = self._http.get(url, params=params, headers=headers)
        except httpx.HTTPError as e:
            raise GoogleError(f"Sheets API に接続できない: {type(e).__name__}") from None
        if r.status_code in (401, 403):
            raise GoogleAuthError(f"Sheets API が拒否 HTTP {r.status_code}（共有の解除や権限の変更の可能性）")
        if r.status_code == 429:
            raise GoogleError("Sheets API の制限（HTTP 429）")
        if r.status_code != 200:
            raise GoogleError(f"Sheets API HTTP {r.status_code}")
        return r.json()

    def fetch(self, spreadsheet_id: str, gid: str = "") -> SheetData:
        """スプレッドシートのタイトルと、指定した gid（空なら最初）のシートの全セルを返す。"""
        meta = self._get(
            f"{SHEETS_URL}/{quote(spreadsheet_id, safe='')}",
            {"fields": "properties.title,sheets.properties(sheetId,title)"},
        )
        sheets = [s["properties"] for s in meta.get("sheets", [])]
        if not sheets:
            raise GoogleError("シートが 1 つもない")
        target = None
        if gid:
            target = next((s for s in sheets if str(s["sheetId"]) == str(gid)), None)
            if target is None:
                raise GoogleError(f"gid={gid} のシートが見つからない")
        else:
            target = sheets[0]
        data = self._get(
            f"{SHEETS_URL}/{quote(spreadsheet_id, safe='')}/values/{quote(_a1_quote(target['title']), safe='')}",
            {"valueRenderOption": "FORMATTED_VALUE"},
        )
        return SheetData(
            spreadsheet_title=meta["properties"]["title"],
            sheet_title=target["title"],
            values=data.get("values", []),
        )


def _error_name(r: httpx.Response) -> str:
    try:
        e = r.json().get("error")
        return e if isinstance(e, str) else str((e or {}).get("status", ""))
    except ValueError:
        return ""
