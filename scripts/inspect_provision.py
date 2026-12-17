"""iOS プロビジョニングプロファイル (.mobileprovision) と証明書 (.p12) の検査ツール。

GBox 等から取り出した購入署名の特性（Team ID、Wildcard か Explicit か、
Keychain / App Group Entitlements の有無、有効期限、.p12 とのペア一致）を
Windows / Linux / macOS どこでも外部コマンド無しで確認できるようにする。

注意:
  - 秘密鍵、パスワード、登録済み UDID の生文字列、証明書バイナリは標準出力・ログに一切出さない。
  - GitHub Actions の自動署名ステップからも `--json` で呼び出し、プロファイルが許可していない
    Entitlement を自動調整するために使用する。
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import plistlib
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_XML_START = b"<?xml"
_PLIST_END = b"</plist>"


class ProvisionParseError(ValueError):
    """プロビジョニングプロファイルの解析失敗。"""


@dataclass(frozen=True)
class ProvisionSummary:
    name: str
    uuid: str
    team_name: str
    team_id: str
    app_id_name: str
    application_identifier: str
    bundle_id_pattern: str
    is_wildcard: bool
    profile_kind: str  # "development" | "enterprise" | "adhoc_or_distribution"
    creation_date: str | None
    expiration_date: str | None
    days_remaining: int | None
    is_expired: bool
    device_count: int
    provisions_all_devices: bool
    keychain_access_groups: list[str]
    app_groups: list[str]
    has_app_groups: bool
    aps_environment: str | None
    cert_sha256_prefixes: list[str]


@dataclass(frozen=True)
class P12VerifyResult:
    ok: bool
    has_private_key: bool
    subject_cn: str | None
    not_valid_after: str | None
    is_expired: bool
    matches_provision_cert: bool
    cert_sha256_prefix: str | None
    error: str | None = None


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def extract_plist_from_mobileprovision(raw: bytes) -> dict[str, Any]:
    """CMS (PKCS#7 DER) で包まれた .mobileprovision から埋め込み XML plist を辞書として取り出す。"""
    start = raw.find(_XML_START)
    end = raw.find(_PLIST_END)
    if start == -1 or end == -1 or end <= start:
        raise ProvisionParseError("有効な XML plist が .mobileprovision 内に見つかりません")
    xml_bytes = raw[start : end + len(_PLIST_END)]
    try:
        loaded = plistlib.loads(xml_bytes)
    except Exception as exc:  # noqa: BLE001
        raise ProvisionParseError(f"plist の解析に失敗しました: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ProvisionParseError("plist のルート要素が辞書ではありません")
    return loaded


def summarize_provision(plist: dict[str, Any], *, now: datetime | None = None) -> ProvisionSummary:
    """解析済み plist から秘密情報を含まない要約を生成する（now はテスト用に注入可能）。"""
    now_utc = _ensure_utc(now) or datetime.now(timezone.utc)
    entitlements = plist.get("Entitlements")
    if not isinstance(entitlements, dict):
        entitlements = {}

    team_ids = plist.get("TeamIdentifier")
    team_id = str(team_ids[0]) if isinstance(team_ids, list) and team_ids else ""
    if not team_id:
        prefix = plist.get("ApplicationIdentifierPrefix")
        if isinstance(prefix, list) and prefix:
            team_id = str(prefix[0])

    app_ident = str(entitlements.get("application-identifier") or "")
    if team_id and app_ident.startswith(f"{team_id}."):
        bundle_pattern = app_ident[len(team_id) + 1 :]
    elif "." in app_ident:
        bundle_pattern = app_ident.split(".", 1)[1]
    else:
        bundle_pattern = app_ident

    is_wildcard = bundle_pattern == "*" or bundle_pattern.endswith(".*")

    provisions_all = bool(plist.get("ProvisionsAllDevices", False))
    get_task_allow = bool(entitlements.get("get-task-allow", False))
    if provisions_all:
        profile_kind = "enterprise"
    elif get_task_allow:
        profile_kind = "development"
    else:
        profile_kind = "adhoc_or_distribution"

    created = _ensure_utc(plist.get("CreationDate") if isinstance(plist.get("CreationDate"), datetime) else None)
    expires = _ensure_utc(plist.get("ExpirationDate") if isinstance(plist.get("ExpirationDate"), datetime) else None)

    days_remaining: int | None = None
    is_expired = False
    if expires is not None:
        delta = expires - now_utc
        days_remaining = int(delta.total_seconds() // 86400)
        is_expired = delta.total_seconds() <= 0

    devices = plist.get("ProvisionedDevices")
    device_count = len(devices) if isinstance(devices, list) else 0

    kc_groups_raw = entitlements.get("keychain-access-groups")
    kc_groups = [str(x) for x in kc_groups_raw] if isinstance(kc_groups_raw, list) else []

    app_groups_raw = entitlements.get("com.apple.security.application-groups")
    app_groups = [str(x) for x in app_groups_raw] if isinstance(app_groups_raw, list) else []

    aps_env = entitlements.get("aps-environment")
    aps_environment = str(aps_env) if isinstance(aps_env, str) else None

    dev_certs = plist.get("DeveloperCertificates")
    cert_prefixes: list[str] = []
    if isinstance(dev_certs, list):
        for cert_der in dev_certs:
            if isinstance(cert_der, (bytes, bytearray)):
                digest = hashlib.sha256(cert_der).hexdigest()[:16]
                cert_prefixes.append(digest)

    return ProvisionSummary(
        name=str(plist.get("Name") or ""),
        uuid=str(plist.get("UUID") or ""),
        team_name=str(plist.get("TeamName") or ""),
        team_id=team_id,
        app_id_name=str(plist.get("AppIDName") or ""),
        application_identifier=app_ident,
        bundle_id_pattern=bundle_pattern,
        is_wildcard=is_wildcard,
        profile_kind=profile_kind,
        creation_date=created.isoformat() if created else None,
        expiration_date=expires.isoformat() if expires else None,
        days_remaining=days_remaining,
        is_expired=is_expired,
        device_count=device_count,
        provisions_all_devices=provisions_all,
        keychain_access_groups=kc_groups,
        app_groups=app_groups,
        has_app_groups=len(app_groups) > 0,
        aps_environment=aps_environment,
        cert_sha256_prefixes=cert_prefixes,
    )


def verify_p12_against_provision(
    p12_bytes: bytes,
    password: str | None,
    plist: dict[str, Any],
    *,
    now: datetime | None = None,
) -> P12VerifyResult:
    """PKCS#12 (.p12) のパスワード・秘密鍵・期限・プロファイル内証明書との一致を検査する。"""
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12

    now_utc = _ensure_utc(now) or datetime.now(timezone.utc)
    pw_bytes = password.encode("utf-8") if password is not None else None
    try:
        private_key, cert, _additional = pkcs12.load_key_and_certificates(p12_bytes, pw_bytes)
    except Exception as exc:  # noqa: BLE001
        return P12VerifyResult(
            ok=False,
            has_private_key=False,
            subject_cn=None,
            not_valid_after=None,
            is_expired=False,
            matches_provision_cert=False,
            cert_sha256_prefix=None,
            error=f".p12 を開けませんでした（パスワードまたは形式を確認してください）: {type(exc).__name__}",
        )

    if cert is None:
        return P12VerifyResult(
            ok=False,
            has_private_key=private_key is not None,
            subject_cn=None,
            not_valid_after=None,
            is_expired=False,
            matches_provision_cert=False,
            cert_sha256_prefix=None,
            error=".p12 内にクライアント証明書が含まれていません",
        )

    cn_attrs = cert.subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)
    subject_cn = str(cn_attrs[0].value) if cn_attrs else None

    not_after = _ensure_utc(cert.not_valid_after_utc)
    is_expired = not_after <= now_utc if not_after is not None else False

    cert_der = cert.public_bytes(serialization.Encoding.DER)
    cert_prefix = hashlib.sha256(cert_der).hexdigest()[:16]

    dev_certs = plist.get("DeveloperCertificates")
    prov_hashes = {
        hashlib.sha256(c).hexdigest()
        for c in (dev_certs if isinstance(dev_certs, list) else [])
        if isinstance(c, (bytes, bytearray))
    }
    matches = hashlib.sha256(cert_der).hexdigest() in prov_hashes

    has_key = private_key is not None
    ok = has_key and (not is_expired) and matches
    err = None
    if not has_key:
        err = ".p12 に秘密鍵が含まれていません"
    elif is_expired:
        err = "証明書の有効期限が切れています"
    elif not matches:
        err = ".p12 の証明書が .mobileprovision の DeveloperCertificates と一致しません"

    return P12VerifyResult(
        ok=ok,
        has_private_key=has_key,
        subject_cn=subject_cn,
        not_valid_after=not_after.isoformat() if not_after else None,
        is_expired=is_expired,
        matches_provision_cert=matches,
        cert_sha256_prefix=cert_prefix,
        error=err,
    )


def export_github_secrets_files(
    out_dir: Path,
    *,
    provision_path: Path,
    p12_path: Path | None,
    password: str | None,
) -> list[Path]:
    """GitHub Actions Secrets 登録用の Base64 ファイルを out_dir 内に書き出す（標準出力には出さない）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    prov_b64 = base64.b64encode(provision_path.read_bytes()).decode("ascii")
    prov_out = out_dir / "IOS_PROVISION_BASE64.txt"
    prov_out.write_text(prov_b64, encoding="ascii")
    written.append(prov_out)

    if p12_path is not None and p12_path.is_file():
        p12_b64 = base64.b64encode(p12_path.read_bytes()).decode("ascii")
        p12_out = out_dir / "IOS_P12_BASE64.txt"
        p12_out.write_text(p12_b64, encoding="ascii")
        written.append(p12_out)

    if password is not None:
        pw_out = out_dir / "IOS_P12_PASSWORD.txt"
        pw_out.write_text(password, encoding="utf-8")
        written.append(pw_out)

    return written


def _auto_discover(certs_dir: Path) -> tuple[Path | None, Path | None, str | None]:
    if not certs_dir.is_dir():
        return None, None, None
    provs = sorted(certs_dir.glob("*.mobileprovision"))
    p12s = sorted(certs_dir.glob("*.p12"))
    pw_file = certs_dir / "cert_password.txt"
    pw = pw_file.read_text(encoding="utf-8").splitlines()[0].strip() if pw_file.is_file() else None
    return (provs[0] if provs else None), (p12s[0] if p12s else None), pw


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GBox / 購入署名の .mobileprovision と .p12 を検査します。")
    parser.add_argument("provision", nargs="?", help=".mobileprovision ファイルのパス（省略時は .certs/ を自動探索）")
    parser.add_argument("--p12", help=".p12 証明書ファイルのパス（省略時は .certs/ を自動探索）")
    parser.add_argument("--password", help=".p12 のパスワード（省略時は .certs/cert_password.txt を参照）")
    parser.add_argument("--json", action="store_true", help="結果を JSON で標準出力へ出す（CI 連携用）")
    parser.add_argument(
        "--export-secrets-dir",
        help="GitHub Secrets 登録用の Base64 テキストを指定ディレクトリ（例: .certs/github_secrets）へ出力",
    )
    args = parser.parse_args(argv)

    auto_prov, auto_p12, auto_pw = _auto_discover(Path(".certs"))
    prov_path = Path(args.provision) if args.provision else auto_prov
    p12_path = Path(args.p12) if args.p12 else auto_p12
    password = args.password if args.password is not None else auto_pw

    if prov_path is None or not prov_path.is_file():
        print(
            "エラー: .mobileprovision が見つかりません。引数で指定するか .certs/ フォルダに配置してください。",
            file=sys.stderr,
        )
        return 2

    plist = extract_plist_from_mobileprovision(prov_path.read_bytes())
    summary = summarize_provision(plist)

    p12_result: P12VerifyResult | None = None
    if p12_path is not None and p12_path.is_file():
        p12_result = verify_p12_against_provision(p12_path.read_bytes(), password, plist)

    if args.export_secrets_dir:
        out_dir = Path(args.export_secrets_dir)
        files = export_github_secrets_files(
            out_dir, provision_path=prov_path, p12_path=p12_path, password=password
        )
        if not args.json:
            print(f"GitHub Secrets 用ファイルを出力しました ({len(files)} 件): {out_dir}")

    if args.json:
        payload: dict[str, Any] = {"provision": asdict(summary)}
        if p12_result is not None:
            payload["p12"] = asdict(p12_result)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("=== Provisioning Profile 検査結果 ===")
        print(f"名前             : {summary.name}")
        print(f"チーム           : {summary.team_name} (Team ID: {summary.team_id})")
        print(f"App ID パターン  : {summary.application_identifier} ({'Wildcard' if summary.is_wildcard else 'Explicit'})")
        print(f"種別             : {summary.profile_kind}")
        print(f"有効期限         : {summary.expiration_date} (残り {summary.days_remaining} 日 / 期限切れ={summary.is_expired})")
        if summary.provisions_all_devices:
            print("対象端末         : 全端末許可 (Enterprise / In-House)")
        else:
            print(f"登録端末数       : {summary.device_count} 台 (UDID 非表示)")
        print(f"Keychain Groups  : {summary.keychain_access_groups}")
        print(f"App Groups       : {summary.app_groups if summary.has_app_groups else 'なし (Shared Keychain で動作)'}")
        if p12_result is not None:
            print("\n=== PKCS#12 (.p12) 照合結果 ===")
            print(f"判定             : {'OK (署名可能)' if p12_result.ok else 'NG'}")
            print(f"Subject CN       : {p12_result.subject_cn}")
            print(f"秘密鍵あり       : {p12_result.has_private_key}")
            print(f"プロファイル一致 : {p12_result.matches_provision_cert}")
            if p12_result.error:
                print(f"理由             : {p12_result.error}")

    if summary.is_expired or (p12_result is not None and not p12_result.ok):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
