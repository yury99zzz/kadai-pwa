"""登録とAPIの通し確認（spec「API設計」「セキュリティ・プライバシー」）。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.main import app
from app.models import Assignment, Course, Invite, User
from app.security import register_limiter

NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def _reset_rate_limit() -> Iterator[None]:
    register_limiter.reset()
    yield
    register_limiter.reset()


@pytest.fixture
def client(db: Session, session_factory: object) -> Iterator[TestClient]:
    app.state.session_factory = session_factory
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def seed(db: Session) -> dict[str, object]:
    """招待コード1つ、コース2つ（うち1つは非表示）、課題2件。"""
    db.add(Invite(code="ABC123", max_uses=5))
    db.add(Course(id=1, name="測量学(3Q)", first_synced_at=NOW, is_default=True))
    db.add(Course(id=2, name="ガイダンス", first_synced_at=NOW, is_hidden=True))
    db.flush()  # 課題より先にコースを入れる（外部キー）
    db.add(
        Assignment(
            id="assignment:10",
            course_id=1,
            type="assignment",
            title="課題No.1",
            due_at=NOW + timedelta(days=1),
            html_url="https://nu.instructure.com/courses/1/assignments/10",
            form_urls='["https://forms.gle/abc"]',
            description="<p>提出してください</p>",
            first_seen_at=NOW,
        )
    )
    db.add(
        Assignment(
            id="assignment:11",
            course_id=2,
            type="assignment",
            title="非表示コースの課題",
            due_at=NOW + timedelta(days=2),
            first_seen_at=NOW,
        )
    )
    db.flush()
    return {"invite": "ABC123"}


def register(client: TestClient, code: str = "ABC123", name: str = "そういち") -> dict:
    res = client.post("/api/register", json={"invite_code": code, "display_name": name})
    assert res.status_code == 201, res.text
    return res.json()


# --- 登録 ---


def test_招待コードで登録できセッションが張られる(client: TestClient, seed: dict) -> None:
    me = register(client)
    assert me["display_name"] == "そういち"
    # 最初の登録者は運用者
    assert me["is_admin"] is True
    # 初期選択のコースに最初からチェックが入る
    assert me["course_count"] == 1

    assert client.get("/api/me").status_code == 200


def test_招待コードは小文字や空白でも通る(client: TestClient, seed: dict) -> None:
    res = client.post("/api/register", json={"invite_code": " abc 123 ", "display_name": "太郎"})
    assert res.status_code == 201


def test_間違った招待コードでは登録できない(client: TestClient, seed: dict) -> None:
    res = client.post("/api/register", json={"invite_code": "ZZZZZZ", "display_name": "太郎"})
    assert res.status_code == 400


def test_無効化された招待コードでは登録できない(client: TestClient, db: Session, seed: dict) -> None:
    db.get(Invite, "ABC123").revoked = True
    db.flush()
    assert client.post(
        "/api/register", json={"invite_code": "ABC123", "display_name": "太郎"}
    ).status_code == 400


def test_期限切れの招待コードでは登録できない(client: TestClient, db: Session, seed: dict) -> None:
    db.get(Invite, "ABC123").expires_at = NOW - timedelta(days=1)
    db.flush()
    assert client.post(
        "/api/register", json={"invite_code": "ABC123", "display_name": "太郎"}
    ).status_code == 400


def test_使用上限に達した招待コードでは登録できない(client: TestClient, db: Session, seed: dict) -> None:
    invite = db.get(Invite, "ABC123")
    invite.max_uses = 1
    invite.used_count = 1
    db.flush()
    assert client.post(
        "/api/register", json={"invite_code": "ABC123", "display_name": "太郎"}
    ).status_code == 400


def test_登録は1分に10回まで(client: TestClient, seed: dict) -> None:
    for _ in range(10):
        client.post("/api/register", json={"invite_code": "ZZZZZZ", "display_name": "太郎"})
    res = client.post("/api/register", json={"invite_code": "ABC123", "display_name": "太郎"})
    assert res.status_code == 429


def test_未登録では自分の情報を見られない(client: TestClient, seed: dict) -> None:
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/assignments").status_code == 401


# --- 設定 ---


def test_通知設定と表示名を変更できる(client: TestClient, seed: dict) -> None:
    register(client)
    res = client.patch(
        "/api/me",
        json={"display_name": "そう", "notify_24h": False, "quiet_start": 1, "quiet_end": 8},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["display_name"] == "そう"
    assert body["notify_24h"] is False
    assert body["quiet_start"] == 1 and body["quiet_end"] == 8


def test_時刻の範囲外は弾く(client: TestClient, seed: dict) -> None:
    register(client)
    assert client.patch("/api/me", json={"quiet_start": 24}).status_code == 422


def test_登録を削除すると見られなくなる(client: TestClient, db: Session, seed: dict) -> None:
    register(client)
    assert client.delete("/api/me").status_code == 204
    assert client.get("/api/me").status_code == 401
    assert db.query(User).count() == 0


# --- コース選択 ---


def test_提出済みは新しい順_未提出は締切が近い順(client: TestClient, db: Session, seed: dict) -> None:
    register(client)
    for i, (title, days) in enumerate([("古い課題", -20), ("最近の課題", -2), ("締切なし", None)], start=20):
        db.add(Assignment(id=f"assignment:{i}", course_id=1, type="assignment", title=title,
                          due_at=None if days is None else NOW + timedelta(days=days), first_seen_at=NOW))
    db.flush()
    for i in (10, 20, 21, 22):
        client.put(f"/api/assignments/assignment:{i}/done")
    # 提出済み：締切が新しい順（締切なしは末尾）
    assert [a["title"] for a in client.get("/api/assignments?status=done").json()] == [
        "課題No.1", "最近の課題", "古い課題", "締切なし"]
    # 未提出に戻した分は、締切が近い順（古い→新しい）のまま
    for i in (10, 20, 21, 22):
        client.delete(f"/api/assignments/assignment:{i}/done")
    assert [a["title"] for a in client.get("/api/assignments?status=pending").json()] == [
        "古い課題", "最近の課題", "課題No.1", "締切なし"]


def test_非表示のコースは一覧に出ない(client: TestClient, seed: dict) -> None:
    register(client)
    courses = client.get("/api/courses").json()
    assert [c["id"] for c in courses] == [1]
    assert courses[0]["selected"] is True


def test_コース選択を保存できる(client: TestClient, seed: dict) -> None:
    register(client)
    res = client.put("/api/me/courses", json={"course_ids": []})
    assert res.status_code == 200
    assert res.json()[0]["selected"] is False

    res = client.put("/api/me/courses", json={"course_ids": [1]})
    assert res.json()[0]["selected"] is True


def test_非表示のコースは選べない(client: TestClient, seed: dict) -> None:
    register(client)
    client.put("/api/me/courses", json={"course_ids": [1, 2]})
    assert client.get("/api/me").json()["course_count"] == 1


# --- 課題 ---


def test_選んだコースの課題だけ返る(client: TestClient, seed: dict) -> None:
    register(client)
    items = client.get("/api/assignments").json()
    assert [a["id"] for a in items] == ["assignment:10"]
    assert items[0]["course_name"] == "測量学(3Q)"
    assert items[0]["form_urls"] == ["https://forms.gle/abc"]


def test_提出済みとミュートの切り替え(client: TestClient, seed: dict) -> None:
    register(client)
    assert client.put("/api/assignments/assignment:10/done").status_code == 204
    assert client.get("/api/assignments?status=pending").json() == []
    done = client.get("/api/assignments?status=done").json()
    assert [a["id"] for a in done] == ["assignment:10"]
    assert done[0]["done"] is True

    assert client.delete("/api/assignments/assignment:10/done").status_code == 204
    assert len(client.get("/api/assignments?status=pending").json()) == 1

    assert client.put("/api/assignments/assignment:10/mute").status_code == 204
    assert client.get("/api/assignments?status=pending").json() == []
    assert len(client.get("/api/assignments?status=muted").json()) == 1
    assert client.delete("/api/assignments/assignment:10/mute").status_code == 204
    assert len(client.get("/api/assignments?status=pending").json()) == 1


def test_課題の詳細に説明文が入る(client: TestClient, seed: dict) -> None:
    register(client)
    res = client.get("/api/assignments/assignment:10")
    assert res.status_code == 200
    assert res.json()["description"] == "<p>提出してください</p>"


@pytest.mark.parametrize(
    ("saved", "expected"),
    [(None, None), ('["online_upload", "online_url"]', True), ('["online_quiz"]', False), ("こわれた値", None)],
)
def test_ファイルの提出を受け付ける課題かを返す(
    client: TestClient, db: Session, seed: dict, saved: str | None, expected: bool | None
) -> None:
    register(client)
    db.get(Assignment, "assignment:10").submission_types = saved
    db.flush()
    assert client.get("/api/assignments/assignment:10").json()["accepts_upload"] is expected


def test_選んでいないコースの課題の詳細は見られない(client: TestClient, seed: dict) -> None:
    register(client)
    assert client.get("/api/assignments/assignment:10").status_code == 200
    client.put("/api/me/courses", json={"course_ids": []})
    assert client.get("/api/assignments/assignment:10").status_code == 404


def test_消えた課題は返らない(client: TestClient, db: Session, seed: dict) -> None:
    register(client)
    db.get(Assignment, "assignment:10").deleted_at = NOW
    db.flush()
    assert client.get("/api/assignments").json() == []
    assert client.get("/api/assignments/assignment:10").status_code == 404


def test_締切なしは末尾に並ぶ(client: TestClient, db: Session, seed: dict) -> None:
    register(client)
    db.add(
        Assignment(
            id="assignment:12",
            course_id=1,
            type="assignment",
            title="締切なし",
            due_at=None,
            first_seen_at=NOW,
        )
    )
    db.add(
        Assignment(
            id="assignment:13",
            course_id=1,
            type="assignment",
            title="もっと後",
            due_at=NOW + timedelta(days=5),
            first_seen_at=NOW,
        )
    )
    db.flush()
    ids = [a["id"] for a in client.get("/api/assignments").json()]
    assert ids == ["assignment:10", "assignment:13", "assignment:12"]


# --- 他人のデータを触れないこと ---


def test_他の人の提出済みは見えない(client: TestClient, db: Session, seed: dict) -> None:
    register(client)  # 1人目（運用者）
    client.put("/api/assignments/assignment:10/done")

    # 2人目として登録し直す（Cookie を入れ替える）
    client.cookies.clear()
    register(client, name="はなこ")
    items = client.get("/api/assignments?status=pending").json()
    # 1人目が提出済みにしても、2人目には未提出として見える
    assert [a["id"] for a in items] == ["assignment:10"]
    assert client.get("/api/assignments?status=done").json() == []


def test_2人目は運用者にならない(client: TestClient, seed: dict) -> None:
    register(client)
    client.cookies.clear()
    me = register(client, name="はなこ")
    assert me["is_admin"] is False
    assert client.get("/api/admin/status").status_code == 403


# --- 端末の追加 ---


def test_ワンタイムコードで別端末からログインできる(client: TestClient, seed: dict) -> None:
    me = register(client)
    code = client.post("/api/device-codes").json()["code"]

    client.cookies.clear()
    assert client.get("/api/me").status_code == 401

    res = client.post("/api/device-login", json={"code": code})
    assert res.status_code == 200
    assert res.json()["id"] == me["id"]


def test_ワンタイムコードは1回だけ使える(client: TestClient, seed: dict) -> None:
    register(client)
    code = client.post("/api/device-codes").json()["code"]
    client.cookies.clear()
    assert client.post("/api/device-login", json={"code": code}).status_code == 200
    client.cookies.clear()
    assert client.post("/api/device-login", json={"code": code}).status_code == 400


def test_前の端末のセッションは切れない(client: TestClient, seed: dict) -> None:
    register(client)
    first_cookie = dict(client.cookies)
    code = client.post("/api/device-codes").json()["code"]

    client.cookies.clear()
    client.post("/api/device-login", json={"code": code})

    # 1台目の Cookie でもまだ使える
    client.cookies.clear()
    client.cookies.update(first_cookie)
    assert client.get("/api/me").status_code == 200


def test_運用者はメンバーのログイン用コードを発行できる(client: TestClient, seed: dict) -> None:
    """ログインが外れたメンバーが、登録し直さずに同じアカウントへ戻れる。"""
    register(client)  # 運用者
    admin_cookie = dict(client.cookies)
    client.cookies.clear()
    member = register(client, name="はなこ")

    # メンバーは発行できない
    assert client.post(f"/api/admin/users/{member['id']}/device-code").status_code == 403

    client.cookies.clear()
    client.cookies.update(admin_cookie)
    res = client.post(f"/api/admin/users/{member['id']}/device-code")
    assert res.status_code == 200
    expires = datetime.fromisoformat(res.json()["expires_at"].replace("Z", "+00:00"))
    assert expires - datetime.now(timezone.utc) > timedelta(hours=23)
    assert client.post("/api/admin/users/9999/device-code").status_code == 404

    # Cookie をなくしたメンバーが、そのコードで同じアカウントに入る
    client.cookies.clear()
    login = client.post("/api/device-login", json={"code": res.json()["code"]})
    assert login.status_code == 200
    assert login.json()["id"] == member["id"]


def test_開くたびにCookieの期限が延びる(client: TestClient, seed: dict) -> None:
    register(client)
    res = client.get("/api/me")
    cookie = res.headers.get("set-cookie", "")
    assert cookie.startswith("session=")
    assert "Max-Age=31536000" in cookie
    # トークンは変わらない（ほかの API もそのまま使える）
    assert client.get("/api/courses").status_code == 200


def test_最後に開いた時刻は毎回は書かない(client: TestClient, db: Session, seed: dict) -> None:
    """読むだけのAPIが、毎回 DB の書き込みの錠を待たないように。"""
    me = register(client)
    client.get("/api/me")
    user = db.get(User, me["id"])
    first = user.last_seen_at
    assert first is not None

    client.get("/api/me")
    assert user.last_seen_at == first  # 10分以内は書き直さない

    user.last_seen_at = first - timedelta(minutes=11)
    db.flush()
    client.get("/api/me")
    assert user.last_seen_at > first - timedelta(minutes=11)


# --- 運用者向け ---


def test_運用者は状況とコースを見られる(client: TestClient, seed: dict) -> None:
    register(client)
    status_body = client.get("/api/admin/status").json()
    assert status_body["user_count"] == 1
    assert status_body["course_count"] == 2

    courses = client.get("/api/admin/courses").json()
    # 非表示のコースも含む
    assert {c["id"] for c in courses} == {1, 2}
    assert next(c for c in courses if c["id"] == 1)["selected_count"] == 1


def test_運用者はコースの表示名と表示設定を変えられる(client: TestClient, seed: dict) -> None:
    register(client)
    res = client.patch(
        "/api/admin/courses/1", json={"display_name": "測量", "is_hidden": True, "is_default": False}
    )
    assert res.status_code == 200
    assert res.json()["display_name"] == "測量"
    # 非表示にすると本人の一覧から消える
    assert client.get("/api/courses").json() == []


def test_運用者はメンバーの選択コースを変えられる(client: TestClient, seed: dict) -> None:
    admin_cookie = None
    register(client)
    admin_cookie = dict(client.cookies)

    client.cookies.clear()
    member = register(client, name="はなこ")

    client.cookies.clear()
    client.cookies.update(admin_cookie)
    res = client.put(f"/api/admin/users/{member['id']}/courses", json={"course_ids": [1]})
    assert res.status_code == 200
    assert res.json()["course_ids"] == [1]


def test_運用者はメンバーの小テスト自動提出のオンオフを見られる(
    client: TestClient, seed: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "quiz_sharing_enabled", True)
    monkeypatch.setattr(settings, "quiz_in_app_enabled", True)
    monkeypatch.setattr(settings, "quiz_in_app_admin_only", True)
    admin = register(client)
    admin_cookie = dict(client.cookies)
    client.cookies.clear()
    member = register(client, name="はなこ")
    assert client.patch("/api/me", json={"quiz_auto_submit": True}).status_code == 200
    assert client.get("/api/admin/users").status_code == 403

    client.cookies.clear()
    client.cookies.update(admin_cookie)

    def rows() -> dict:
        return {
            u["id"]: (u["quiz_auto_submit"], u["quiz_auto_available"])
            for u in client.get("/api/admin/users").json()
        }

    # 運用者限定の間は、メンバーがオンでも「使えない」と分かる
    assert rows() == {admin["id"]: (False, True), member["id"]: (True, False)}
    monkeypatch.setattr(settings, "quiz_in_app_admin_only", False)
    assert rows()[member["id"]] == (True, True)


def test_運用者は招待コードを発行して無効化できる(client: TestClient, seed: dict) -> None:
    register(client)
    created = client.post("/api/admin/invites", json={"expires_in_days": 14, "max_uses": 3}).json()
    assert len(created["code"]) == 6
    assert created["max_uses"] == 3

    revoked = client.delete(f"/api/admin/invites/{created['code']}").json()
    assert revoked["revoked"] is True

    client.cookies.clear()
    assert client.post(
        "/api/register", json={"invite_code": created["code"], "display_name": "太郎"}
    ).status_code == 400


def test_運用者は自分を削除できない(client: TestClient, seed: dict) -> None:
    me = register(client)
    assert client.delete(f"/api/admin/users/{me['id']}").status_code == 400


def test_運用者はメンバーを削除できる(client: TestClient, seed: dict) -> None:
    register(client)
    admin_cookie = dict(client.cookies)
    client.cookies.clear()
    member = register(client, name="はなこ")

    client.cookies.clear()
    client.cookies.update(admin_cookie)
    assert client.delete(f"/api/admin/users/{member['id']}").status_code == 204
    assert len(client.get("/api/admin/users").json()) == 1


# --- 通知の送り先 ---


def test_通知先の登録と削除(client: TestClient, seed: dict) -> None:
    register(client)
    sub = {
        "endpoint": "https://fcm.googleapis.com/fcm/send/abc",
        "p256dh": "key",
        "auth": "auth",
        "user_agent": "iPhone",
    }
    assert client.post("/api/push/subscriptions", json=sub).status_code == 204
    assert client.get("/api/me").json()["push_count"] == 1

    # 同じ endpoint を送り直しても増えない
    assert client.post("/api/push/subscriptions", json=sub).status_code == 204
    assert client.get("/api/me").json()["push_count"] == 1

    assert client.request(
        "DELETE", "/api/push/subscriptions", json={"endpoint": sub["endpoint"]}
    ).status_code == 204
    assert client.get("/api/me").json()["push_count"] == 0


def test_VAPID未設定ならテスト通知は503(client: TestClient, seed: dict) -> None:
    register(client)
    assert client.post("/api/push/test").status_code == 503
    assert client.get("/api/push/vapid-public-key").status_code == 503


def test_管理画面のメンバーに通知オフと最後に通知が届いた日時が出る(client: TestClient, db: Session, seed: dict) -> None:
    from app.models import PushSubscription

    admin = register(client, name="運用者")
    client.cookies.clear()
    member = register(client, name="友人")
    sent_at = NOW - timedelta(hours=3)
    db.add(PushSubscription(user_id=admin["id"], endpoint="https://example.test/a", p256dh="k", auth="a",
                            last_success_at=sent_at))
    db.flush()
    client.cookies.clear()
    # 運用者でログインし直す（ワンタイムコードは使わず、セッションを作り直す）
    from app.models import UserSession
    from app.security import hash_token, new_session_token

    token = new_session_token()
    db.add(UserSession(user_id=admin["id"], token_hash=hash_token(token)))
    db.flush()
    client.cookies.set("session", token)
    users = {u["display_name"]: u for u in client.get("/api/admin/users").json()}
    assert users["運用者"]["push_count"] == 1
    assert users["運用者"]["last_push_at"] is not None
    assert users["友人"]["push_count"] == 0 and users["友人"]["last_push_at"] is None
    assert member["id"] == users["友人"]["id"]
