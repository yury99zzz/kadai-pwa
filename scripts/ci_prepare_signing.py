"""GitHub Actions 上で購入署名 (.mobileprovision) に合わせて .app / .appex の Info.plist と Entitlements を整える補助スクリプト。"""

from __future__ import annotations

import argparse
import plistlib
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.inspect_provision import extract_plist_from_mobileprovision, summarize_provision  # noqa: E402


def prepare_signed_bundle(
    provision_path: Path,
    app_dir: Path,
    out_certs_dir: Path,
    *,
    default_bundle_id: str = "jp.ac.nu.cit.kadai.app",
) -> dict[str, object]:
    """プロファイルの Team ID・Wildcard/Explicit・App Groups に合わせて Info.plist と署名用 entitlements を生成する。"""
    prov_bytes = provision_path.read_bytes()
    raw_plist = extract_plist_from_mobileprovision(prov_bytes)
    prov_ent = raw_plist.get("Entitlements") if isinstance(raw_plist.get("Entitlements"), dict) else {}
    summary = summarize_provision(raw_plist)
    team = summary.team_id
    if not team:
        raise ValueError("プロファイルから TeamIdentifier を取得できませんでした")

    if summary.is_wildcard:
        if summary.bundle_id_pattern == "*":
            main_bid = default_bundle_id
        else:
            # 例: "com.vendor.*" -> "com.vendor.kadai"
            prefix = summary.bundle_id_pattern[:-1]  # 末尾の '*' を除去して '.' を残す
            main_bid = f"{prefix}kadai"
    else:
        main_bid = summary.bundle_id_pattern

    def patch_info_plist(plist_path: Path, new_bid: str) -> None:
        data = plistlib.loads(plist_path.read_bytes())
        data["CFBundleIdentifier"] = new_bid
        plist_path.write_bytes(plistlib.dumps(data, fmt=plistlib.FMT_XML))

    def write_entitlements(out_path: Path, bid: str, *, is_main_app: bool = False) -> None:
        ent: dict[str, object] = {
            "application-identifier": f"{team}.{bid}",
            "com.apple.developer.team-identifier": team,
            "keychain-access-groups": [f"{team}.kadai.shared", f"{team}.{bid}"],
        }
        if summary.has_app_groups:
            ent["com.apple.security.application-groups"] = summary.app_groups
        if summary.profile_kind == "development":
            ent["get-task-allow"] = True
        if is_main_app:
            for opt_key in (
                "com.apple.developer.usernotifications.time-sensitive",
                "com.apple.developer.kernel.increased-memory-limit",
            ):
                if prov_ent.get(opt_key) is True:
                    ent[opt_key] = True
        out_path.write_bytes(plistlib.dumps(ent, fmt=plistlib.FMT_XML))

    out_certs_dir.mkdir(parents=True, exist_ok=True)
    patch_info_plist(app_dir / "Info.plist", main_bid)
    shutil.copyfile(provision_path, app_dir / "embedded.mobileprovision")
    app_ent_path = out_certs_dir / "app.entitlements"
    write_entitlements(app_ent_path, main_bid, is_main_app=True)

    plugins_dir = app_dir / "PlugIns"
    kept_extensions: list[str] = []
    if plugins_dir.is_dir():
        if summary.is_wildcard:
            for appex in sorted(plugins_dir.glob("*.appex")):
                suffix = appex.stem.lower().replace("kadai", "") or "ext"
                ext_bid = f"{main_bid}.{suffix}"
                patch_info_plist(appex / "Info.plist", ext_bid)
                shutil.copyfile(provision_path, appex / "embedded.mobileprovision")
                write_entitlements(out_certs_dir / f"{appex.stem}.entitlements", ext_bid)
                kept_extensions.append(appex.name)
        else:
            # 単一 Explicit App ID プロファイルでは別 Bundle ID を持つ .appex を署名できないため除外する
            shutil.rmtree(plugins_dir)

    return {
        "team_id": team,
        "main_bundle_id": main_bid,
        "is_wildcard": summary.is_wildcard,
        "kept_extensions": kept_extensions,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("provision", type=Path)
    parser.add_argument("app_dir", type=Path)
    parser.add_argument("out_certs_dir", type=Path)
    args = parser.parse_args(argv)
    info = prepare_signed_bundle(args.provision, args.app_dir, args.out_certs_dir)
    print(
        f"Prepared bundle: team={info['team_id']} bundle_id={info['main_bundle_id']} "
        f"wildcard={info['is_wildcard']} extensions={info['kept_extensions']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
