"""ポータルの画面（HTML）を読む。ネットワークには触れない。

教務掲示一覧（prtlkkir.do）：休講・補講・時間割変更（教室変更）
メッセージ受信一覧（wbasmgjr.do）：大学からのお知らせ
画面の作りは docs/portal_analysis.md。作りが変わって読めない時は PortalLayoutError を出す（黙って 0 件にしない）。
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from ..timetable import room_label

JST = ZoneInfo("Asia/Tokyo")

KIND_CANCEL = "cancel"  # 休講
KIND_MAKEUP = "makeup"  # 補講
KIND_CHANGE = "change"  # 時間割変更（教室変更など）
KIND_BY_LABEL = {"休講": KIND_CANCEL, "補講": KIND_MAKEUP, "時間割変更": KIND_CHANGE}
KIND_LABEL = {v: k for k, v in KIND_BY_LABEL.items()}

WEEKDAY_CHARS = "月火水木金土日"
NO_CHANGE = "[変更はありません]"

_COUNT_RE = re.compile(r"(\d+)-(\d+)件表示/(\d+)件中")
_POSTED_RE = re.compile(r"(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})")
_MD_RE = re.compile(r"(\d{1,2})/(\d{1,2})")
_INDEX_RE = re.compile(r"messgIndex=(\d+)")
_KOUGICD_RE = re.compile(r"kougicd=([0-9A-Za-z]+)")
_RISYUNEN_RE = re.compile(r"risyunen=(\d{4})")
_SLOT_RE = re.compile(rf"^([{WEEKDAY_CHARS}])(\d)$")
_PERIOD_RE = re.compile(r"(\d)\s*時限")
_ROOM_RE = re.compile(r"^(\d{1,2})-([0-9A-Za-z]+)教室$")
_FILE_RE = re.compile(r"sessionFileId=(\d+)")
_SELECT_MSGR_RE = re.compile(r"selectMsgr\((\d+)\)")
_RANGE_RE = re.compile(r"(\d{4})/(\d{2})/(\d{2})\s*\([^)]*\)\s*(\d{1,2}):(\d{2})")


class PortalLayoutError(Exception):
    """画面の作りが想定と違う（大学側の変更の疑い）。"""


def norm(text: str | None) -> str:
    """空白を 1 つにまとめる（文字はそのまま。講義名の「Ⅰ」などを崩さない）。"""
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def nfkc(text: str | None) -> str:
    """全角数字などを半角にしてから空白をまとめる（曜日時限・日付・時限・教室に使う）。"""
    return norm(unicodedata.normalize("NFKC", text or ""))


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def _lines(td: Tag) -> list[str]:
    """<br> で区切られた値を行の配列にする（空行は捨てる）。"""
    out: list[str] = []
    for part in td.get_text("\n").split("\n"):
        t = norm(part)
        if t:
            out.append(t)
    return out


def is_error_page(html: str) -> bool:
    return "システムが期待しない操作" in html or bool(re.search(r"<h2>\s*エラー\s*</h2>", html))


def is_login_page(html: str) -> bool:
    return 'name="loginForm"' in html and 'name="password"' in html


def is_logged_in(html: str) -> bool:
    return "logout.do" in html and not is_login_page(html)


def parse_count(html: str) -> tuple[int, int, int] | None:
    """「1-10件表示/133件中」→ (1, 10, 133)。表示が無ければ None。"""
    m = _COUNT_RE.search(html)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def parse_posted_at(text: str) -> datetime | None:
    """「2026/12/07 20:16」（日本時間）→ UTC。"""
    m = _POSTED_RE.search(text)
    if not m:
        return None
    y, mo, d, h, mi = (int(x) for x in m.groups())
    return datetime(y, mo, d, h, mi, tzinfo=JST).astimezone(timezone.utc)


def academic_date(text: str, risyunen: int) -> date | None:
    """「12/15 (火)」を年度（4月始まり）から日付にする。1〜3月は翌年。"""
    m = _MD_RE.search(nfkc(text))
    if not m:
        return None
    mo, d = int(m.group(1)), int(m.group(2))
    year = risyunen if mo >= 4 else risyunen + 1
    try:
        return date(year, mo, d)
    except ValueError:
        return None


def parse_slot(text: str) -> tuple[str | None, int | None]:
    """「火３」→ ("火", 3)。「他他」などは (None, None)。"""
    m = _SLOT_RE.match(nfkc(text).replace(" ", ""))
    return (m.group(1), int(m.group(2))) if m else (None, None)


def room_display(raw: str) -> str:
    """「37-505教室」→「37号館505」。アプリの時間割（39号館301）と同じ書き方にする。"""
    t = nfkc(raw)
    m = _ROOM_RE.match(t)
    if m:
        return f"{int(m.group(1))}号館{m.group(2)}"
    # 「37803」のような番号だけの書き方もある（時間割のシートと同じ形）
    if re.fullmatch(r"\d{5}", t.strip()):
        return room_label(t.strip())
    if t.startswith("教室なし"):
        return "教室なし"
    return t


def join_rooms(rooms: list[str]) -> str:
    """複数の教室は「A または B」（CLAUDE.md：決め打ちしない）。"""
    shown: list[str] = []
    for r in rooms:
        d = room_display(r)
        if d and d not in shown:
            shown.append(d)
    return " または ".join(shown)


# ---------------------------------------------------------------------------
# フォーム
# ---------------------------------------------------------------------------


def form_fields(html: str, action_contains: str) -> list[tuple[str, str]]:
    """画面のフォームの送る値（ブラウザが送るのと同じ）。ボタン・チェックの無い欄・dummy は除く。

    timestamp（画面ごとの合図）もここで拾う。これを送らないとエラー画面になる。
    """
    soup = _soup(html)
    form = None
    for f in soup.find_all("form"):
        if action_contains in (f.get("action") or "") and f.find("input", attrs={"name": "timestamp"}):
            form = f
            break
    if form is None:
        raise PortalLayoutError(f"フォームが見つからない: {action_contains}")
    out: list[tuple[str, str]] = []
    for el in form.find_all(["input", "select", "textarea"]):
        name = el.get("name")
        if not name or name == "dummy" or el.has_attr("disabled"):
            continue
        if el.name == "input":
            typ = (el.get("type") or "text").lower()
            if typ in ("button", "submit", "image", "reset", "file"):
                continue
            if typ in ("checkbox", "radio") and not el.has_attr("checked"):
                continue
            out.append((name, el.get("value") or ""))
        elif el.name == "select":
            opts = el.find_all("option")
            sel = next((o for o in opts if o.has_attr("selected")), opts[0] if opts else None)
            out.append((name, (sel.get("value") if sel and sel.has_attr("value") else (sel.get_text() if sel else "")) or ""))
        else:
            out.append((name, el.get_text() or ""))
    return out


def replace_fields(
    fields: list[tuple[str, str]],
    drop: tuple[str, ...] = (),
    set_: dict[str, str] | None = None,
    add: list[tuple[str, str]] | None = None,
) -> list[tuple[str, str]]:
    """フォームの値を差し替える。drop の名前は全部外し、set_ は値を置き換え（無ければ足す）、add は足す。"""
    set_ = dict(set_ or {})
    out: list[tuple[str, str]] = []
    for k, v in fields:
        if k in drop:
            continue
        if k in set_:
            out.append((k, set_.pop(k)))
        else:
            out.append((k, v))
    out.extend(set_.items())
    out.extend(add or [])
    return out


# ---------------------------------------------------------------------------
# 教務掲示一覧（休講・補講・時間割変更）
# ---------------------------------------------------------------------------


@dataclass
class KkirRow:
    """一覧の 1 行。index は今のページでの番号（詳細を開く時に使う）。"""

    index: int
    kind: str
    course_name: str
    slot_text: str
    teachers: str
    summary: str
    posted_at: datetime | None

    @property
    def key(self) -> str:
        """同じ掲示かどうかの印（一覧に出ている値だけで作る）。"""
        posted = self.posted_at.isoformat() if self.posted_at else ""
        raw = "|".join([self.kind, self.course_name, self.slot_text, self.teachers, self.summary, posted])
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @property
    def is_range(self) -> bool:
        return "～" in self.summary or "〜" in self.summary


def parse_kkir_list(html: str) -> tuple[list[KkirRow], int]:
    """一覧のページを読む → (行, 全体の件数)。0 件の画面なら ([], 0)。"""
    if is_error_page(html):
        raise PortalLayoutError("教務掲示一覧がエラー画面")
    soup = _soup(html)
    rows: list[KkirRow] = []
    for tr in soup.find_all("tr"):
        a = tr.find("a", href=_INDEX_RE)
        if a is None:
            continue
        tds = tr.find_all("td", recursive=False)
        if len(tds) < 6:
            continue
        kind_label = norm(tds[0].get_text())
        kind = KIND_BY_LABEL.get(kind_label)
        if kind is None:
            continue
        m = _INDEX_RE.search(a.get("href") or "")
        assert m is not None
        rows.append(
            KkirRow(
                index=int(m.group(1)),
                kind=kind,
                course_name=norm(a.get_text()),
                slot_text=nfkc(tds[2].get_text()),
                teachers="、".join(_lines(tds[3])),
                summary=" / ".join(_lines(tds[4])),
                posted_at=parse_posted_at(tds[5].get_text()),
            )
        )
    count = parse_count(html)
    if count is None:
        if rows:
            raise PortalLayoutError("件数の表示が見つからない")
        if "教務掲示一覧" not in html:
            raise PortalLayoutError("教務掲示一覧の画面ではない")
        return [], 0
    return rows, count[2]


@dataclass
class KkirDetail:
    """掲示の詳細。fields は「休講の理由」などの見出し → 値（行の配列）。"""

    kind: str
    slot_text: str
    course_name: str
    teachers: list[str]
    rooms: list[str]
    period_text: str
    dates: list[str]
    fields: dict[str, list[str]]
    code: str | None
    risyunen: int | None

    def field_text(self, *labels: str) -> str:
        for label in labels:
            vals = [v for v in self.fields.get(label, []) if v != NO_CHANGE]
            if vals:
                return "\n".join(vals)
        return ""


def parse_kkir_detail(html: str) -> KkirDetail:
    if is_error_page(html):
        raise PortalLayoutError("掲示の詳細がエラー画面")
    soup = _soup(html)
    h2 = soup.find("h2")
    title = norm(h2.get_text()) if h2 else ""
    kind = next((v for k, v in KIND_BY_LABEL.items() if f"({k}情報)" in title), None)
    if kind is None:
        raise PortalLayoutError(f"掲示の詳細の題が想定外: {title}")
    tables = soup.find_all("table", class_="form")
    if len(tables) < 2:
        raise PortalLayoutError("掲示の詳細の表が足りない")

    # 1 つ目の表：見出しの行（曜日時限・講義・教員・教室・期間・日付）とその値の行
    data_rows = [tr for tr in tables[0].find_all("tr") if "label_nodot" not in (tr.get("class") or [])]
    values: list[Tag] = []
    for tr in data_rows:
        tds = [td for td in tr.find_all("td", recursive=False) if "line_y_label" not in (td.get("class") or [])]
        if len(tds) >= 6:
            values = tds
            break
    if not values:
        raise PortalLayoutError("掲示の詳細の時間割の行が見つからない")

    fields: dict[str, list[str]] = {}
    for tr in tables[1].find_all("tr"):
        label_td = tr.find("td", class_="label")
        if label_td is None:
            continue
        tds = [td for td in tr.find_all("td", recursive=False) if td is not label_td and "line_y_label" not in (td.get("class") or [])]
        if tds:
            fields[norm(label_td.get_text())] = _lines(tds[-1])

    m_code = _KOUGICD_RE.search(html)
    m_year = _RISYUNEN_RE.search(html)
    return KkirDetail(
        kind=kind,
        slot_text=nfkc(values[0].get_text()),
        course_name=norm(values[1].get_text()),
        teachers=_lines(values[2]),
        rooms=_lines(values[3]),
        period_text=norm(values[4].get_text()),
        dates=_lines(values[5]),
        fields=fields,
        code=m_code.group(1).lower() if m_code else None,
        risyunen=int(m_year.group(1)) if m_year else None,
    )


@dataclass
class ClassNotice:
    """アプリで使う形にした休講・補講・教室変更。"""

    kind: str
    code: str | None
    year: int | None
    course_name: str
    slot_text: str
    weekday: str | None
    period_no: int | None
    teachers: str
    rooms_before: str
    period_text: str
    dates: list[date]
    is_range: bool
    new_period: int | None = None
    new_slot_text: str = ""
    new_rooms: str = ""
    new_teachers: str = ""
    reason: str = ""
    makeup_info: str = ""
    remark: str = ""
    sender: str = ""

    @property
    def date_from(self) -> date | None:
        return min(self.dates) if self.dates else None

    @property
    def date_to(self) -> date | None:
        return max(self.dates) if self.dates else None


def build_notice(row: KkirRow, detail: KkirDetail, fallback_year: int) -> ClassNotice:
    """一覧の行と詳細から、アプリで使う形にする。日付は年度（シラバスのリンクの risyunen）から決める。"""
    year = detail.risyunen or fallback_year
    dates = [d for d in (academic_date(t, year) for t in detail.dates) if d is not None]
    weekday, period_no = parse_slot(detail.slot_text or row.slot_text)
    n = ClassNotice(
        kind=detail.kind,
        code=detail.code,
        year=year,
        course_name=detail.course_name or row.course_name,
        slot_text=detail.slot_text or row.slot_text,
        weekday=weekday,
        period_no=period_no,
        teachers="、".join(detail.teachers) or row.teachers,
        rooms_before=join_rooms(detail.rooms),
        period_text=detail.period_text,
        dates=sorted(set(dates)),
        # 時間割変更は「始まり〜終わり」。休講・補講は一覧に「～」がある時だけ期間
        is_range=detail.kind == KIND_CHANGE and len(dates) >= 2 or row.is_range,
        remark=detail.field_text("備考"),
        sender=detail.field_text("送信者"),
    )
    if detail.kind == KIND_CANCEL:
        n.reason = detail.field_text("休講の理由")
        n.makeup_info = detail.field_text("補講の実施")
    elif detail.kind == KIND_MAKEUP:
        m = _PERIOD_RE.search(nfkc(detail.field_text("補講を行う時限")))
        n.new_period = int(m.group(1)) if m else period_no
        n.new_rooms = join_rooms(detail.fields.get("補講を行う教室", []))
        n.new_teachers = detail.field_text("補講を行う教員")
    else:
        n.new_slot_text = detail.field_text("変更後の時間割")
        _w, p = parse_slot(n.new_slot_text)
        n.new_period = p
        n.new_rooms = join_rooms([r for r in detail.fields.get("変更後の教室", []) if r != NO_CHANGE])
        n.new_teachers = detail.field_text("変更後の教員")
    return n


# ---------------------------------------------------------------------------
# メッセージ受信一覧（大学からのお知らせ）
# ---------------------------------------------------------------------------


@dataclass
class MessageRow:
    index: int
    msg_id: int
    title: str
    kind: str
    sender: str
    received_at: datetime | None
    read: bool


def parse_message_list(html: str) -> tuple[list[MessageRow], int]:
    if is_error_page(html):
        raise PortalLayoutError("メッセージ受信一覧がエラー画面")
    soup = _soup(html)
    table = soup.find(id="messglist")
    rows: list[MessageRow] = []
    if table is not None:
        for tr in table.find_all("tr"):
            a = tr.find("a", onclick=_SELECT_MSGR_RE)
            box = tr.find("input", attrs={"name": "values(messgIds)"})
            if a is None or box is None:
                continue
            tds = tr.find_all("td", recursive=False)
            if len(tds) < 6:
                continue
            m = _SELECT_MSGR_RE.search(a.get("onclick") or "")
            assert m is not None
            try:
                msg_id = int(box.get("value") or "")
            except ValueError:
                continue
            rows.append(
                MessageRow(
                    index=int(m.group(1)),
                    msg_id=msg_id,
                    title=norm(a.get_text()),
                    kind=norm(tds[2].get_text()),
                    sender=norm(tds[3].get_text()),
                    received_at=parse_posted_at(tds[4].get_text()),
                    read=bool(norm(tds[5].get_text())),
                )
            )
    count = parse_count(html)
    if count is None:
        if rows or "メッセージ受信一覧" not in html:
            raise PortalLayoutError("メッセージ受信一覧の件数が見つからない")
        return [], 0
    return rows, count[2]


@dataclass
class Attachment:
    name: str
    session_file_id: str


@dataclass
class MessageDetail:
    sender: str
    kind: str
    title: str
    body: str
    urls: list[str]
    attachments: list[Attachment]
    posted_from: datetime | None
    posted_to: datetime | None
    # 宛先の人数（学生・教職員）。名前は読まない。少人数宛は本人向けの可能性があるので、メンバーには出さない
    recipients_students: int | None
    recipients_staff: int | None = None
    extra: dict[str, str] = field(default_factory=dict)


def _body_text(td: Tag) -> str:
    for br in td.find_all("br"):
        br.replace_with("\n")
    lines = [re.sub(r"[ \t　]+", " ", ln).strip() for ln in td.get_text().split("\n")]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def parse_message_detail(html: str) -> MessageDetail:
    if is_error_page(html):
        raise PortalLayoutError("お知らせの詳細がエラー画面")
    soup = _soup(html)
    table = soup.find("table", class_="detail")
    if table is None:
        raise PortalLayoutError("お知らせの詳細の表が見つからない")
    values: dict[str, Tag] = {}
    attachments: list[Attachment] = []
    current = ""
    for tr in table.find_all("tr"):
        label = tr.find("td", class_="label")
        if label is not None:
            current = norm(label.get_text())
        item = tr.find("td", class_="item")
        if item is None:
            continue
        if current == "添付ファイル":
            for a in item.find_all("a", href=_FILE_RE):
                m = _FILE_RE.search(a.get("href") or "")
                assert m is not None
                attachments.append(Attachment(name=norm(a.get_text()) or "添付ファイル", session_file_id=m.group(1)))
            continue
        values.setdefault(current, item)

    def text(label: str) -> str:
        td = values.get(label)
        return norm(td.get_text()) if td is not None else ""

    title = text("タイトル")
    if not title:
        raise PortalLayoutError("お知らせのタイトルが読めない")
    body_td = values.get("本文")
    urls: list[str] = []
    url_td = values.get("ＵＲＬ") or values.get("URL")
    if url_td is not None:
        for a in url_td.find_all("a", href=True):
            href = a["href"].strip()
            if href.startswith(("http://", "https://")) and href not in urls:
                urls.append(href)
    posted_from = posted_to = None
    span = values.get("掲示期間")
    if span is not None:
        found = _RANGE_RE.findall(span.get_text())
        dts = [datetime(int(y), int(mo), int(d), int(h), int(mi), tzinfo=JST).astimezone(timezone.utc) for y, mo, d, h, mi in found]
        posted_from = dts[0] if dts else None
        posted_to = dts[1] if len(dts) > 1 else None

    students = staff = None
    dialog = soup.find(id="mgsrsendlistdialog")
    if dialog is not None:
        g = dialog.find(id="gakseListContents")
        k = dialog.find(id="kyosyListContents")
        for box, setter in ((g, "s"), (k, "t")):
            if box is None:
                continue
            c = parse_count(str(box))
            n = c[2] if c else (0 if "件中" not in str(box) else None)
            if setter == "s":
                students = n
            else:
                staff = n
    return MessageDetail(
        sender=text("送信者"),
        kind=text("メッセージ種別"),
        title=title,
        body=_body_text(body_td) if body_td is not None else "",
        urls=urls,
        attachments=attachments,
        posted_from=posted_from,
        posted_to=posted_to,
        recipients_students=students,
        recipients_staff=staff,
    )


def attachment_filename(content_disposition: str | None) -> str | None:
    """ダウンロードのファイル名。ポータルは UTF-8 のまま送ってくるので、latin-1 として来た文字を戻す。"""
    if not content_disposition:
        return None
    m = re.search(r'filename\*=UTF-8\'\'([^;]+)', content_disposition, re.I)
    if m:
        from urllib.parse import unquote

        return unquote(m.group(1))
    m = re.search(r'filename="?([^";]+)"?', content_disposition)
    if not m:
        return None
    raw = m.group(1)
    try:
        return raw.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return raw
