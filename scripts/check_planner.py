"""開発ステップ0：日大の Canvas で Planner API が使えるかを確かめるスクリプト。

確認すること（docs/spec.md「Canvas連携仕様」の実装前の確認事項）:
  1. トークンが有効か
  2. GET /api/v1/planner/items が使えるか（Link ヘッダのページ送りも）
  3. 返ってくる項目に 締切 / コースID / URL が含まれるか
  4. GET /api/v1/courses?enrollment_state=active でコース一覧が取れるか

使い方:
  pip install -r scripts/requirements.txt
  cp .env.example .env   # CANVAS_BASE_URL と CANVAS_TOKEN を埋める
  python scripts/check_planner.py

Canvas へのリクエストは同時に送らず 1 つずつ順番に送る（spec のルール）。
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "scripts" / "out"
JST = timezone(timedelta(hours=9))

MAX_PAGES = 20  # 暴走防止。足りなければ増やす


def fail(message: str) -> None:
    print(f"NG: {message}", file=sys.stderr)
    sys.exit(1)


def load_config() -> tuple[str, str]:
    load_dotenv(ROOT / ".env")
    base_url = (os.getenv("CANVAS_BASE_URL") or "").rstrip("/")
    token = os.getenv("CANVAS_TOKEN") or ""
    if not base_url:
        fail(".env の CANVAS_BASE_URL が空。例: https://cty-nu.instructure.com")
    if not token:
        fail(".env の CANVAS_TOKEN が空。Canvas の「アカウント → 設定 → 新しいアクセストークン」で発行する")
    return base_url, token


def to_jst(value: str | None) -> str:
    """Canvas の ISO8601（UTC）を日本時間の文字列にする。"""
    if not value:
        return "-"
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    return dt.astimezone(JST).strftime("%Y-%m-%d %H:%M")


def next_link(link_header: str | None) -> str | None:
    """Link ヘッダから rel="next" の URL を取り出す。"""
    if not link_header:
        return None
    for part in link_header.split(","):
        m = re.match(r'\s*<([^>]+)>\s*;\s*rel="?next"?', part)
        if m:
            return m.group(1)
    return None


def get(client: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
    res = client.get(url, **kwargs)
    if res.status_code == 401:
        fail("401 Unauthorized。トークンが無効か期限切れ")
    if res.status_code == 403:
        fail(f"403 Forbidden。権限またはレート制限: {res.text[:200]}")
    if res.status_code == 404:
        fail(f"404 Not Found。{url} が使えない（Planner API が無効の可能性）")
    res.raise_for_status()
    return res


def check_self(client: httpx.Client, base_url: str) -> None:
    print("== 1. トークンの確認 ==")
    me = get(client, f"{base_url}/api/v1/users/self").json()
    print(f"  ユーザー: {me.get('name')} (id={me.get('id')})")
    print()


def fetch_planner_items(client: httpx.Client, base_url: str) -> list[dict[str, Any]]:
    print("== 2. Planner API の取得 ==")
    start_date = (date.today() - timedelta(days=1)).isoformat()
    url = f"{base_url}/api/v1/planner/items"
    params: dict[str, Any] | None = {"start_date": start_date, "per_page": 100}

    items: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        res = get(client, url, params=params)
        batch = res.json()
        if not isinstance(batch, list):
            fail(f"配列が返らなかった: {str(batch)[:200]}")
        items.extend(batch)
        print(f"  page {page}: {len(batch)} 件（累計 {len(items)}）")
        nxt = next_link(res.headers.get("Link"))
        if not nxt:
            break
        url, params = nxt, None  # next の URL にはクエリが含まれる
    else:
        print(f"  ! {MAX_PAGES} ページで打ち切った。MAX_PAGES を増やすこと")

    print(f"  start_date={start_date} / 合計 {len(items)} 件")
    print()
    return items


def summarize(items: list[dict[str, Any]], base_url: str) -> bool:
    print("== 3. 返ってくる項目の確認（完了条件：締切・コースID・URL）==")
    if not items:
        print("  0 件だった。学期の切り替わりなどで課題が無い可能性がある。")
        print("  start_date を過去にずらして再実行し、それでも 0 ならコースごとの取得に切り替える。")
        print()
        return False

    types = Counter(i.get("plannable_type") for i in items)
    print("  plannable_type の内訳: " + ", ".join(f"{k}={v}" for k, v in types.most_common()))

    has_due = has_course = has_url = 0
    rows: list[tuple[str, str, str, str, str]] = []
    for i in items:
        plannable = i.get("plannable") or {}
        # 締切は plannable.due_at（課題）/ todo_date（予定）のどちらかに入る
        due = plannable.get("due_at") or i.get("plannable_date") or plannable.get("todo_date")
        course_id = i.get("course_id")
        # Planner は "/courses/.../assignments/..." の相対パスで返すので絶対URLにする
        raw_url = i.get("html_url") or plannable.get("html_url")
        html_url = f"{base_url}{raw_url}" if raw_url and raw_url.startswith("/") else raw_url
        has_due += bool(due)
        has_course += bool(course_id)
        has_url += bool(html_url)
        rows.append(
            (
                str(i.get("plannable_type")),
                str(plannable.get("title") or plannable.get("name") or "-")[:28],
                to_jst(due),
                str(course_id or "-"),
                "有" if html_url else "無",
            )
        )

    n = len(items)
    print(f"  締切あり  : {has_due}/{n}")
    print(f"  コースID  : {has_course}/{n}")
    print(f"  URL       : {has_url}/{n}")
    print()
    print("  先頭 10 件:")
    print(f"    {'type':<20} {'タイトル':<28} {'締切(JST)':<16} {'courseId':<10} URL")
    for r in rows[:10]:
        print(f"    {r[0]:<20} {r[1]:<28} {r[2]:<16} {r[3]:<10} {r[4]}")
    print()

    # 締切のある課題系の項目が、コースIDとURLを揃えて取れていれば合格とみなす
    graded = [
        i
        for i in items
        if i.get("plannable_type") in {"assignment", "quiz", "discussion_topic", "sub_assignment"}
    ]
    ok = bool(graded) and all(i.get("course_id") for i in graded) and has_url > 0
    return ok


def check_courses(client: httpx.Client, base_url: str) -> list[dict[str, Any]]:
    print("== 4. コース一覧の確認 ==")
    courses = get(
        client,
        f"{base_url}/api/v1/courses",
        params={"enrollment_state": "active", "per_page": 100},
    ).json()
    print(f"  {len(courses)} コース")
    for c in courses[:20]:
        print(f"    id={c.get('id'):<8} {c.get('course_code') or '-':<16} {c.get('name')}")
    if len(courses) > 20:
        print(f"    ... 他 {len(courses) - 20} コース")
    print()
    return courses


def save_raw(items: list[dict[str, Any]], courses: list[dict[str, Any]]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / "planner_raw.json"
    path.write_text(
        json.dumps({"planner_items": items, "courses": courses}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"生レスポンスを保存: {path}（Git 管理外）")


def main() -> None:
    # Windows のコンソールは既定が cp932 で日本語が化けるため UTF-8 に固定する
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass

    base_url, token = load_config()
    print(f"Canvas: {base_url}\n")

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    with httpx.Client(headers=headers, timeout=30.0) as client:
        check_self(client, base_url)
        items = fetch_planner_items(client, base_url)
        ok = summarize(items, base_url)
        courses = check_courses(client, base_url)

    save_raw(items, courses)
    print()
    if ok:
        print("判定: OK / Planner API で締切・コースID・URL が取れる。この方式で進める")
    else:
        print("判定: 要検討 / Planner API だけでは足りない。"
              "GET /api/v1/courses/:id/assignments への切り替えを検討する")
        sys.exit(2)


if __name__ == "__main__":
    main()
