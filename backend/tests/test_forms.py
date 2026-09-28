"""フォームURLの抽出（spec「Canvas連携仕様」）。"""

from __future__ import annotations

import pytest

from app.canvas.forms import extract_form_urls, is_form_url


@pytest.mark.parametrize(
    "url",
    [
        "https://docs.google.com/forms/d/e/1FAIpQ/viewform",
        "http://docs.google.com/forms/d/e/1FAIpQ/viewform",
        "https://forms.gle/abc123",
        "https://forms.office.com/r/xyz",
        "https://forms.microsoft.com/r/xyz",
    ],
)
def test_対象のURLを認識する(url: str) -> None:
    assert is_form_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/forms/d/e/1FAIpQ/viewform",
        "https://docs.google.com/document/d/abc/edit",  # フォームではない
        "https://evildocs.google.com.attacker.net/forms/x",  # 似せたドメイン
        "https://forms.gle.attacker.net/abc",
        "https://nu.instructure.com/courses/1/assignments/2",
    ],
)
def test_対象外のURLは拾わない(url: str) -> None:
    assert not is_form_url(url)


def test_リンクと裸のURLの両方から抽出する() -> None:
    html = (
        '<p>提出は<a href="https://docs.google.com/forms/d/e/AAA/viewform?usp=sf_link">こちら</a></p>'
        "<p>予備: https://forms.gle/bbb123。</p>"
    )
    assert extract_form_urls(html) == [
        "https://docs.google.com/forms/d/e/AAA/viewform?usp=sf_link",
        "https://forms.gle/bbb123",
    ]


def test_重複は1つにまとめ順番を保つ() -> None:
    html = (
        "<a href='https://forms.gle/zzz'>1</a>"
        '<a href="https://docs.google.com/forms/d/e/AAA/viewform">2</a>'
        "<a href='https://forms.gle/zzz'>3</a>"
    )
    assert extract_form_urls(html) == [
        "https://forms.gle/zzz",
        "https://docs.google.com/forms/d/e/AAA/viewform",
    ]


def test_HTMLエスケープを戻す() -> None:
    html = '<a href="https://docs.google.com/forms/d/e/AAA/viewform?a=1&amp;b=2">出す</a>'
    assert extract_form_urls(html) == [
        "https://docs.google.com/forms/d/e/AAA/viewform?a=1&b=2"
    ]


def test_末尾の句読点を落とす() -> None:
    assert extract_form_urls("提出先 https://forms.gle/ccc。") == ["https://forms.gle/ccc"]
    assert extract_form_urls("提出先 https://forms.gle/ddd).") == ["https://forms.gle/ddd"]


def test_説明文がない() -> None:
    assert extract_form_urls(None) == []
    assert extract_form_urls("") == []
    assert extract_form_urls("<p>フォームなし</p>") == []
