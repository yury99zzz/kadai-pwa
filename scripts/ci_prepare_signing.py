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
    default_bundle_id: str = "com.yury99zzz.kadai",
    extension_profiles: dict[str, Path] | None = None,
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

    def write_entitlements(
        out_path: Path, bid: str, *, is_main_app: bool = False, profile=summary
    ) -> None:
        ent: dict[str, object] = {
            "application-identifier": f"{team}.{bid}",
            "com.apple.developer.team-identifier": team,
            "keychain-access-groups": [f"{team}.kadai.shared", f"{team}.{bid}"],
        }
        if profile.has_app_groups:
            ent["com.apple.security.application-groups"] = profile.app_groups
        if profile.profile_kind == "development":
            ent["get-task-allow"] = True
        if is_main_app:
            for opt_key in (
                "com.apple.developer.usernotifications.time-sensitive",
                "com.apple.developer.kernel.increased-memory-limit",
            ):
                if prov_ent.get(opt_key) is True:
                    ent[opt_key] = True
            # 通知（APNs）。プロファイルに入っている時だけ付ける
            if prov_ent.get("aps-environment"):
                ent["aps-environment"] = prov_ent["aps-environment"]
        out_path.write_bytes(plistlib.dumps(ent, fmt=plistlib.FMT_XML))

    out_certs_dir.mkdir(parents=True, exist_ok=True)
    patch_info_plist(app_dir / "Info.plist", main_bid)
    shutil.copyfile(provision_path, app_dir / "embedded.mobileprovision")
    app_ent_path = out_certs_dir / "app.entitlements"
    write_entitlements(app_ent_path, main_bid, is_main_app=True)

    plugins_dir = app_dir / "PlugIns"
    kept_extensions: list[str] = []
    removed_extensions: list[str] = []
    profiles = dict(extension_profiles or {})

    def sign_extension(appex: Path, ext_bid: str, profile_path: Path, profile) -> None:
        patch_info_plist(appex / "Info.plist", ext_bid)
        shutil.copyfile(profile_path, appex / "embedded.mobileprovision")
        write_entitlements(out_certs_dir / f"{appex.stem}.entitlements", ext_bid, profile=profile)
        kept_extensions.append(appex.name)

    if plugins_dir.is_dir():
        for appex in sorted(plugins_dir.glob("*.appex")):
            ext_path = profiles.pop(appex.stem, None)
            if ext_path is not None:
                ext_summary = summarize_provision(extract_plist_from_mobileprovision(ext_path.read_bytes()))
                ext_bid = ext_summary.bundle_id_pattern
                # 拡張の Bundle ID は、本体の Bundle ID の下（本体.◯◯）でないと iOS が入れない
                if ext_summary.team_id != team or ext_summary.is_wildcard or not ext_bid.startswith(f"{main_bid}."):
                    raise ValueError(f"{appex.stem} のプロファイルが本体と合いません: {ext_bid}")
                sign_extension(appex, ext_bid, ext_path, ext_summary)
            elif summary.is_wildcard:
                suffix = {"KadaiShareExtension": "share", "KadaiWidgets": "widgets"}.get(
                    appex.stem, appex.stem.lower().replace("kadai", "") or "ext"
                )
                sign_extension(appex, f"{main_bid}.{suffix}", provision_path, summary)
            else:
                # 単一 Explicit App ID プロファイルでは別 Bundle ID を持つ .appex を署名できないため除外する
                shutil.rmtree(appex)
                removed_extensions.append(appex.name)
        if not any(plugins_dir.iterdir()):
            plugins_dir.rmdir()
    if profiles:
        # プロファイルを渡したのに拡張が無いのは、ビルドの取りこぼし。黙って外さず止める
        raise ValueError(f"プロファイルに対応する拡張がありません: {', '.join(sorted(profiles))}")

    return {
        "team_id": team,
        "main_bundle_id": main_bid,
        "is_wildcard": summary.is_wildcard,
        "kept_extensions": kept_extensions,
        "removed_extensions": removed_extensions,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("provision", type=Path)
    parser.add_argument("app_dir", type=Path)
    parser.add_argument("out_certs_dir", type=Path)
    parser.add_argument(
        "--extension",
        action="append",
        default=[],
        metavar="NAME=PROFILE",
        help="拡張ごとのプロファイル（例: KadaiWidgets=widgets.mobileprovision）",
    )
    parser.add_argument(
        "--allow-missing-extensions",
        action="store_true",
        help="署名できない拡張を外したまま続ける（ウィジェットと共有が使えない版になる）",
    )
    args = parser.parse_args(argv)
    extensions = {name: Path(path) for name, path in (item.split("=", 1) for item in args.extension)}
    info = prepare_signed_bundle(
        args.provision, args.app_dir, args.out_certs_dir, extension_profiles=extensions
    )
    print(
        f"Prepared bundle: team={info['team_id']} bundle_id={info['main_bundle_id']} "
        f"wildcard={info['is_wildcard']} extensions={info['kept_extensions']}"
    )
    removed = info["removed_extensions"]
    if removed:
        # 黙って機能の欠けた版を配らないように止める。"::" で始まる行は GitHub Actions の注記になる
        level = "warning" if args.allow_missing_extensions else "error"
        print(
            f"::{level}::署名できない拡張を外しました: {', '.join(removed)}"
            "（ウィジェット・カウントダウン・共有からの提出が使えません）"
        )
        if not args.allow_missing_extensions:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
