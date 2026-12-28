"""scripts/inspect_provision.py の単体テスト。

本物の秘密鍵や UDID をリポジトリに置かず、テスト内で一時生成した自己署名 PKCS#12 と
疑似 CMS ラップ済み .mobileprovision バイナリで検査ロジックと秘密情報の非露出を確認する。
"""

from __future__ import annotations

import datetime as dt
import json
import plistlib
import sys
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.inspect_provision import (  # noqa: E402
    ProvisionParseError,
    extract_plist_from_mobileprovision,
    main,
    summarize_provision,
    verify_p12_against_provision,
)


def _make_cert_and_p12(
    cn: str = "iPhone Distribution: Test Signer",
    password: str = "test-pass-123",
    valid_days: int = 365,
    base_now: dt.datetime | None = None,
) -> tuple[bytes, bytes]:
    now = base_now or dt.datetime(2026, 12, 17, 0, 0, tzinfo=dt.timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=valid_days))
        .sign(key, hashes.SHA256())
    )
    cert_der = cert.public_bytes(serialization.Encoding.DER)
    p12_bytes = pkcs12.serialize_key_and_certificates(
        name=b"signer",
        key=key,
        cert=cert,
        cas=None,
        encryption_algorithm=serialization.BestAvailableEncryption(password.encode("utf-8")),
    )
    return cert_der, p12_bytes


def _wrap_cms(plist_dict: dict[str, object]) -> bytes:
    xml = plistlib.dumps(plist_dict, fmt=plistlib.FMT_XML)
    # 実際の .mobileprovision と同じく前後に DER バイナリが付いた状態を模す
    return b"\x30\x82\x12\x34\x06\x09\x2a\x86\x48" + xml + b"\x00\x00\xff\xfe"


def test_wildcard_provision_summary_hides_udids() -> None:
    now = dt.datetime(2026, 12, 17, 3, 0, tzinfo=dt.timezone.utc)
    cert_der, _ = _make_cert_and_p12(base_now=now)
    secret_udid = "00008130-00123456789ABCDE"
    raw = _wrap_cms(
        {
            "Name": "GBox Wildcard Profile",
            "UUID": "11111111-2222-3333-4444-555555555555",
            "TeamName": "Purchased Team LLC",
            "TeamIdentifier": ["K9L8M7N6P5"],
            "AppIDName": "Wildcard",
            "CreationDate": now - dt.timedelta(days=10),
            "ExpirationDate": now + dt.timedelta(days=355),
            "ProvisionedDevices": [secret_udid, "00008120-9999999999999999"],
            "DeveloperCertificates": [cert_der],
            "Entitlements": {
                "application-identifier": "K9L8M7N6P5.*",
                "com.apple.developer.team-identifier": "K9L8M7N6P5",
                "get-task-allow": False,
                "keychain-access-groups": ["K9L8M7N6P5.*"],
            },
        }
    )

    plist = extract_plist_from_mobileprovision(raw)
    summary = summarize_provision(plist, now=now)

    assert summary.team_id == "K9L8M7N6P5"
    assert summary.is_wildcard is True
    assert summary.bundle_id_pattern == "*"
    assert summary.profile_kind == "adhoc_or_distribution"
    assert summary.days_remaining == 355
    assert summary.is_expired is False
    assert summary.device_count == 2
    assert summary.has_app_groups is False
    assert summary.keychain_access_groups == ["K9L8M7N6P5.*"]
    # 要約の中に生の UDID が絶対に含まれないこと
    assert secret_udid not in json.dumps(summary.__dict__)


def test_explicit_app_group_provision_and_p12_match(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    now = dt.datetime(2026, 12, 17, 3, 0, tzinfo=dt.timezone.utc)
    secret_pw = "SuperSecretP12Pass!"
    cert_der, p12_bytes = _make_cert_and_p12(password=secret_pw, base_now=now)
    _, other_p12 = _make_cert_and_p12(cn="Other Cert", password=secret_pw, base_now=now)

    plist_dict = {
        "Name": "Explicit Profile",
        "UUID": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "TeamName": "Explicit Dev",
        "TeamIdentifier": ["A1B2C3D4E5"],
        "AppIDName": "Kadai Explicit",
        "CreationDate": now - dt.timedelta(days=1),
        "ExpirationDate": now + dt.timedelta(days=100),
        "ProvisionedDevices": ["00008130-0011223344556677"],
        "DeveloperCertificates": [cert_der],
        "Entitlements": {
            "application-identifier": "A1B2C3D4E5.com.yury99zzz.kadai",
            "get-task-allow": True,
            "keychain-access-groups": ["A1B2C3D4E5.*"],
            "com.apple.security.application-groups": ["group.com.yury99zzz.kadai"],
        },
    }
    prov_file = tmp_path / "test.mobileprovision"
    p12_file = tmp_path / "test.p12"
    prov_file.write_bytes(_wrap_cms(plist_dict))
    p12_file.write_bytes(p12_bytes)

    plist = extract_plist_from_mobileprovision(prov_file.read_bytes())
    ok_res = verify_p12_against_provision(p12_bytes, secret_pw, plist, now=now)
    assert ok_res.ok is True
    assert ok_res.matches_provision_cert is True

    wrong_pw = verify_p12_against_provision(p12_bytes, "wrong", plist, now=now)
    assert wrong_pw.ok is False
    assert wrong_pw.error is not None

    mismatch = verify_p12_against_provision(other_p12, secret_pw, plist, now=now)
    assert mismatch.ok is False
    assert mismatch.matches_provision_cert is False

    # CLI JSON モードと Secrets 書き出しの確認（標準出力にパスワードが出ないこと）
    secrets_dir = tmp_path / "secrets_out"
    code = main(
        [
            str(prov_file),
            "--p12",
            str(p12_file),
            "--password",
            secret_pw,
            "--export-secrets-dir",
            str(secrets_dir),
            "--json",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert secret_pw not in out
    parsed = json.loads(out)
    assert parsed["provision"]["has_app_groups"] is True
    assert parsed["provision"]["is_wildcard"] is False
    assert parsed["p12"]["ok"] is True
    assert (secrets_dir / "IOS_PROVISION_BASE64.txt").is_file()
    assert (secrets_dir / "IOS_P12_BASE64.txt").is_file()
    assert (secrets_dir / "IOS_P12_PASSWORD.txt").read_text(encoding="utf-8") == secret_pw


def test_invalid_mobileprovision_raises() -> None:
    with pytest.raises(ProvisionParseError):
        extract_plist_from_mobileprovision(b"not-a-valid-cms-blob")


def test_ci_prepare_signing_wildcard_keeps_widgets_and_share(tmp_path: Path) -> None:
    from scripts.ci_prepare_signing import prepare_signed_bundle

    now = dt.datetime(2026, 12, 17, 3, 0, tzinfo=dt.timezone.utc)
    cert_der, _ = _make_cert_and_p12(base_now=now)
    prov_file = tmp_path / "wildcard.mobileprovision"
    prov_file.write_bytes(
        _wrap_cms(
            {
                "Name": "Wildcard",
                "UUID": "1234",
                "TeamName": "Team",
                "TeamIdentifier": ["T123456789"],
                "CreationDate": now,
                "ExpirationDate": now + dt.timedelta(days=300),
                "DeveloperCertificates": [cert_der],
                "Entitlements": {
                    "application-identifier": "T123456789.*",
                    "keychain-access-groups": ["T123456789.*"],
                },
            }
        )
    )

    app_dir = tmp_path / "Payload" / "KadaiApp.app"
    ext_dir = app_dir / "PlugIns" / "KadaiWidgets.appex"
    ext_dir.mkdir(parents=True)
    (app_dir / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "orig.app"}))
    (ext_dir / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "orig.app.widgets"}))
    share = app_dir / "PlugIns" / "KadaiShareExtension.appex"
    share.mkdir()
    (share / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "orig.app.share"}))

    out_certs = tmp_path / "out_certs"
    res = prepare_signed_bundle(prov_file, app_dir, out_certs)

    assert res["team_id"] == "T123456789"
    assert res["main_bundle_id"] == "com.yury99zzz.kadai"
    assert res["kept_extensions"] == ["KadaiShareExtension.appex", "KadaiWidgets.appex"]
    share_plist = plistlib.loads((share / "Info.plist").read_bytes())
    assert share_plist["CFBundleIdentifier"] == "com.yury99zzz.kadai.share"
    assert (app_dir / "embedded.mobileprovision").is_file()
    assert (ext_dir / "embedded.mobileprovision").is_file()

    ext_plist = plistlib.loads((ext_dir / "Info.plist").read_bytes())
    assert ext_plist["CFBundleIdentifier"] == "com.yury99zzz.kadai.widgets"
    ext_ent = plistlib.loads((out_certs / "KadaiWidgets.entitlements").read_bytes())
    assert "T123456789.kadai.shared" in ext_ent["keychain-access-groups"]


def test_prepare_signed_bundle_with_per_extension_profiles(tmp_path: Path) -> None:
    """固定型のプロファイルを本体と拡張ごとに渡すと、拡張が残り、それぞれの Bundle ID と App Group になる。"""
    from scripts.ci_prepare_signing import prepare_signed_bundle

    now = dt.datetime(2026, 12, 27, 3, 0, tzinfo=dt.timezone.utc)
    cert_der, _ = _make_cert_and_p12(base_now=now)

    def profile(name: str, bundle_id: str) -> Path:
        path = tmp_path / f"{name}.mobileprovision"
        path.write_bytes(
            _wrap_cms(
                {
                    "Name": name,
                    "UUID": name,
                    "TeamName": "Team",
                    "TeamIdentifier": ["T123456789"],
                    "CreationDate": now,
                    "ExpirationDate": now + dt.timedelta(days=300),
                    "DeveloperCertificates": [cert_der],
                    "Entitlements": {
                        "application-identifier": f"T123456789.{bundle_id}",
                        "com.apple.security.application-groups": ["group.com.example.app"],
                    },
                }
            )
        )
        return path

    app_dir = tmp_path / "Payload" / "KadaiApp.app"
    widgets = app_dir / "PlugIns" / "KadaiWidgets.appex"
    share = app_dir / "PlugIns" / "KadaiShareExtension.appex"
    for directory in (widgets, share):
        directory.mkdir(parents=True)
        (directory / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "orig"}))
    (app_dir / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "orig"}))

    out_certs = tmp_path / "out_certs"
    res = prepare_signed_bundle(
        profile("main", "com.example.app"),
        app_dir,
        out_certs,
        extension_profiles={"KadaiWidgets": profile("widgets", "com.example.app.widgets")},
    )

    # プロファイルを渡さなかった拡張は、固定型では署名できないので外れる
    assert res["kept_extensions"] == ["KadaiWidgets.appex"]
    assert not share.exists()
    ext_plist = plistlib.loads((widgets / "Info.plist").read_bytes())
    assert ext_plist["CFBundleIdentifier"] == "com.example.app.widgets"
    ext_ent = plistlib.loads((out_certs / "KadaiWidgets.entitlements").read_bytes())
    assert ext_ent["application-identifier"] == "T123456789.com.example.app.widgets"
    assert ext_ent["com.apple.security.application-groups"] == ["group.com.example.app"]

    # 本体の下にない Bundle ID や、対応する拡張がないプロファイルは止める
    with pytest.raises(ValueError):
        prepare_signed_bundle(
            profile("main", "com.example.app"),
            app_dir,
            out_certs,
            extension_profiles={"KadaiWidgets": profile("other", "com.other.widgets")},
        )
    with pytest.raises(ValueError):
        prepare_signed_bundle(
            profile("main", "com.example.app"),
            app_dir,
            out_certs,
            extension_profiles={"Missing": profile("widgets", "com.example.app.widgets")},
        )
