"""配信設定と端末側の保存先が変わっていないことを確認する。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_HTTPSサイトだけに一年間のHSTSを設定する():
    config = (ROOT / "Caddyfile").read_text("utf8")
    header = 'header Strict-Transport-Security "max-age=31536000"'
    assert config.count("Strict-Transport-Security") == 2
    for site in ("{$DOMAIN:localhost}", "toeic-word.duckdns.org"):
        assert header in config.split(site + " {", 1)[1].split("\n}", 1)[0]


def test_通知トークンの旧保存先は削除だけに使う():
    source = (ROOT / "ios/KadaiApp/App/AppServices.swift").read_text("utf8")
    assert [line.strip() for line in source.splitlines() if '"apns_token"' in line] == [
        'UserDefaults.standard.removeObject(forKey: "apns_token")'
    ]
