"""課題の説明文からフォームのURLを抜き出す（spec「Canvas連携仕様」）。

対象は docs.google.com/forms, forms.gle, forms.office.com, forms.microsoft.com。
説明文は Canvas が返す HTML なので、リンクの href と本文中の裸のURLの両方を見る。
"""

from __future__ import annotations

import html
import re

# ホスト名（とパス）の条件。サブドメインは許すが、末尾一致で別ドメインを弾く
_FORM_PATTERNS = (
    re.compile(r"^https?://(?:[\w-]+\.)*docs\.google\.com/forms/", re.I),
    re.compile(r"^https?://(?:[\w-]+\.)*forms\.gle/", re.I),
    re.compile(r"^https?://(?:[\w-]+\.)*forms\.office\.com/", re.I),
    re.compile(r"^https?://(?:[\w-]+\.)*forms\.microsoft\.com/", re.I),
)

_HREF_RE = re.compile(r"""<a\b[^>]*?\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.I | re.S)
_BARE_URL_RE = re.compile(r'https?://[^\s<>"\'\])}]+', re.I)
# 本文末尾に付きやすい句読点を落とす
_TRAILING = ".,;:!?)]}'\"、。）］｝"


def _normalize(url: str) -> str:
    return html.unescape(url.strip()).rstrip(_TRAILING)


def is_form_url(url: str) -> bool:
    return any(p.match(url) for p in _FORM_PATTERNS)


def extract_form_urls(description_html: str | None) -> list[str]:
    """説明文からフォームURLを重複なく、出てきた順で返す。"""
    if not description_html:
        return []

    candidates: list[str] = []
    for m in _HREF_RE.finditer(description_html):
        candidates.append(m.group(1) or m.group(2) or m.group(3) or "")
    candidates.extend(_BARE_URL_RE.findall(description_html))

    found: list[str] = []
    for raw in candidates:
        url = _normalize(raw)
        if is_form_url(url) and url not in found:
            found.append(url)
    return found
