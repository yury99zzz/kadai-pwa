"""学部時間割スプレッドシートを読むための Google OAuth 更新トークンを取る（1 回だけ実行）。

使い方:
  python scripts/google_auth.py            # 認可 URL を表示して待つ。ブラウザで許可すると
                                           # GOOGLE_REFRESH_TOKEN が .env に書き込まれる
  python scripts/google_auth.py --check    # 更新トークンでスプレッドシートが読めるか確かめる

スコープは spreadsheets.readonly（読み取りのみ）。トークンは画面に出さず .env にだけ書く。
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
PORT = 8765
REDIRECT = f"http://127.0.0.1:{PORT}/"


def write_env(key: str, value: str) -> None:
    text = ENV_PATH.read_text(encoding="utf-8")
    line = f"{key}={value}"
    if re.search(rf"^{key}=.*$", text, flags=re.M):
        text = re.sub(rf"^{key}=.*$", lambda _m: line, text, flags=re.M)
    else:
        text += f"\n{line}\n"
    ENV_PATH.write_text(text, encoding="utf-8")


def authorize() -> None:
    cid, secret = os.environ["GOOGLE_OAUTH_CLIENT_ID"], os.environ["GOOGLE_OAUTH_CLIENT_SECRET"]
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    url = AUTH_URL + "?" + urlencode(
        {
            "client_id": cid,
            "redirect_uri": REDIRECT,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    got: dict[str, str] = {}
    done = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            q = parse_qs(urlparse(self.path).query)
            got.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("許可を受け取りました。このタブは閉じて構いません。".encode())
            done.set()

        def log_message(self, *args: object) -> None:  # アクセスログを出さない
            pass

    server = HTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print("次の URL をブラウザで開き、大学アカウントで許可してください:\n")
    print(url, flush=True)
    if not done.wait(timeout=600):
        sys.exit("NG: 10 分以内に許可がありませんでした")
    server.shutdown()
    if got.get("state") != state or "code" not in got:
        sys.exit(f"NG: 許可を受け取れませんでした（{got.get('error', 'state 不一致')}）")
    r = httpx.post(
        TOKEN_URL,
        data={
            "client_id": cid,
            "client_secret": secret,
            "code": got["code"],
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": REDIRECT,
        },
        timeout=30,
    )
    if r.status_code != 200 or "refresh_token" not in r.json():
        sys.exit(f"NG: トークン交換に失敗 HTTP {r.status_code} {r.json().get('error')}")
    write_env("GOOGLE_REFRESH_TOKEN", r.json()["refresh_token"])
    print("OK: 更新トークンを .env に書き込みました（値は表示しません）")


def check() -> None:
    r = httpx.post(
        TOKEN_URL,
        data={
            "client_id": os.environ["GOOGLE_OAUTH_CLIENT_ID"],
            "client_secret": os.environ["GOOGLE_OAUTH_CLIENT_SECRET"],
            "refresh_token": os.environ["GOOGLE_REFRESH_TOKEN"],
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    if r.status_code != 200:
        sys.exit(f"NG: アクセストークンを取れません HTTP {r.status_code} {r.json().get('error')}")
    token = r.json()["access_token"]
    sheet = os.environ["TIMETABLE_SHEET_ID"]
    meta = httpx.get(
        f"https://sheets.googleapis.com/v4/spreadsheets/{sheet}",
        params={"fields": "properties.title,sheets.properties(sheetId,title,gridProperties)"},
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    if meta.status_code != 200:
        sys.exit(f"NG: スプレッドシートを読めません HTTP {meta.status_code} {meta.text[:200]}")
    j = meta.json()
    print("OK:", j["properties"]["title"])
    for s in j["sheets"]:
        p = s["properties"]
        print("  シート", p["sheetId"], p["title"], p.get("gridProperties"))


if __name__ == "__main__":
    load_dotenv(ENV_PATH)
    check() if "--check" in sys.argv else authorize()
