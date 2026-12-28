"""配布前に各バンドルの設定と権限を確認する。"""
import os
import plistlib
import subprocess
import sys
from pathlib import Path

work = Path(os.environ["WORK"])
team = os.environ["TEAM_ID"]
archive = work / "Stroke.xcarchive"
prepare = sys.argv[1] == "prepare"
root = archive / "Products/Applications" if prepare else work / "check/Payload"
app, = root.glob("*.app")


def read(path):
    return plistlib.loads(path.read_bytes())


def write(path, data):
    path.write_bytes(plistlib.dumps(data))


def check(bundle, config, suffix):
    info = read(bundle / "Info.plist")
    identifier = "com.yury99zzz.kadai" + suffix
    required = {
        "CFBundleIdentifier": identifier,
        "CFBundleShortVersionString": os.environ["VERSION"],
        "CFBundleVersion": os.environ["BUILD"],
        "CFBundlePackageType": "XPC!" if suffix else "APPL",
    }
    for key, value in required.items():
        if info.get(key) != value:
            raise SystemExit(f"{identifier} の {key} が設定と一致しません")
    read(bundle / "PrivacyInfo.xcprivacy")
    source = Path(__file__).parent / "Config" / f"{config}.entitlements"
    expected = plistlib.loads(source.read_bytes().replace(b"$(AppIdentifierPrefix)", (team + ".").encode()))
    expected["application-identifier"] = f"{team}.{identifier}"
    expected["com.apple.developer.team-identifier"] = team
    if prepare:
        path = work / f"{config}.plist"
        write(path, expected)
        subprocess.run(["codesign", "--force", "--sign", "-", "--entitlements", path, bundle], check=True)
    else:
        subprocess.run(["codesign", "--verify", "--strict", bundle], check=True)
        actual = plistlib.loads(subprocess.check_output(["codesign", "-d", "--entitlements", "-", "--xml", bundle]))
        profile = plistlib.loads(subprocess.check_output(["security", "cms", "-D", "-i", bundle / "embedded.mobileprovision"]))
        if actual.get("get-task-allow") or "ProvisionedDevices" in profile or profile.get("ProvisionsAllDevices"):
            raise SystemExit(f"{identifier} がストア配布用ではありません")
        for key, value in expected.items():
            signed = actual.get(key)
            if isinstance(value, list) and isinstance(signed, list):
                if all(item in signed for item in value):
                    continue
            if signed != value:
                raise SystemExit(f"{identifier} の署名で {key} が一致しません")
            print(f"{identifier} の {key} を確認しました")


# 内側から順に署名し、最後に本体の署名を確定する。
check(app / "PlugIns/KadaiWidgets.appex", "KadaiWidgets", ".widgets")
check(app / "PlugIns/KadaiShareExtension.appex", "KadaiShare", ".share")
check(app, "KadaiApp", "")
if prepare:
    metadata = read(archive / "Info.plist")
    metadata["ApplicationProperties"]["Team"] = team
    write(archive / "Info.plist", metadata)
    write(work / "export.plist", {
        "method": "app-store-connect",
        "destination": "export",
        "teamID": team,
        "signingStyle": "automatic",
        "manageAppVersionAndBuildNumber": False,
    })
