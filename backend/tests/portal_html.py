"""大学ポータルの画面の見本（2026-12-11 に取った画面の作りを元に、人名などを架空のものに替えたもの）。"""

from __future__ import annotations

LOGIN_PAGE = """<html><body>
<form name="loginForm" method="post" action="/Campusweb/login.do;jsessionid=ABC">
<input type="hidden" name="buttonName" value=""><input type="hidden" name="lang" value="1">
<input type="text" name="userId"><input type="password" name="password">
<input type="button" value="ログイン" onclick="exec('login', this)">
</form></body></html>"""

TOP_LOGGED_IN = """<html><body><form action="/Campusweb/logout.do" method="post"></form>
<div>ログインユーザ ： 利用者</div></body></html>"""

ERROR_PAGE = """<html><body><form action="/Campusweb/logout.do"></form><td id="main"><div id="title"><h2> エラー </h2></div>
ユーザによってシステムが期待しない操作が行われました。</td></body></html>"""


def _kkir_form(ts: str) -> str:
    return f"""<form name="prtalActionForm" id="form" method="post" action="/Campusweb/prtlkkir.do">
<input type="hidden" name="buttonName" value=""><input type="hidden" name="timestamp" value="{ts}">
<input type="hidden" name="value(pageCount)" value="" id="pageCount"><input type="hidden" name="value(maxCount)" value="" id="maxCount">
<input type="hidden" value="dummy" name="dummy" id="selectButtonName">
<select name="maxDispListCount"><option value="10" selected="selected">10</option><option value="20">20</option></select>
<input type="checkbox" name="values(msgsyucds)" value="11" checked="checked">
<input type="checkbox" name="values(msgsyucds)" value="12" checked="checked">
<input type="checkbox" name="values(msgsyucds)" value="13" checked="checked">
<input type="text" name="value(rsunam)" value="">
<input type="checkbox" name="value(keijijyoken)" value="1" checked="checked">
<input type="hidden" name="value(detailSearchShowFlg)" value="2">
<input type="button" id="searchMessgList" value="検索する">
"""


def kkir_row(i: int, kind: str, name: str, slot: str, teachers: list[str], detail: str, posted: str) -> str:
    t = "".join(f" {x}<br>" for x in teachers)
    return f"""<tr class="column_odd"> <td> {kind} </td> <td> <a href="/Campusweb/prtlkkir.do?buttonName=selectMessg&amp;messgIndex={i}">{name}</a> </td>
<td>{slot}</td> <td>{t}</td> <td> {detail} </td> <td> {posted} </td> </tr>"""


def kkir_list(rows: list[str], start: int, total: int, ts: str = "1000") -> str:
    count = f"{start}-{start + len(rows) - 1}件表示/{total}件中" if total else ""
    return f"""<html><body><form action="/Campusweb/logout.do"></form><td id="main"><h2> 教務掲示一覧 </h2>
{_kkir_form(ts)}
<table><tr><td>{count}</td></tr>
<tr><th>種別</th><th>講義名</th><th>曜日時限</th><th>担当教員</th><th>詳細</th><th>掲示日</th></tr>
{''.join(rows)}
</table></form></td></body></html>"""


ROW_CANCEL = kkir_row(0, "休講", "デザイン工学", "月４", ["山田 一郎"], "対象日 ： 12/14 (月) <br> 理由 ： 公務", "2026/12/10 09:16")
ROW_CHANGE = kkir_row(1, "時間割変更", "制御工学Ⅰ", "火３", ["佐藤 次郎"], "対象日 ： 12/15 (火) ～ 1/19 (火) <br> 変更内容 ： 教室", "2026/12/07 20:16")
ROW_MAKEUP = kkir_row(2, "補講", "歴史学", "木２", ["鈴木 三郎"], "対象日 ： 12/22 (火) <br> 時限 ： ５ <br> 教室 ： 教室なし【教・基】", "2026/12/10 14:00")


def _detail(kind_title: str, top: list[str], date_header: str, fields: list[tuple[str, str]], code: str) -> str:
    cells = '<td class="line_y_label"></td>'.join(f"<td>{v}</td>" for v in top)
    rows = "".join(
        f'<tr> <td class="label" width="20%">{k}</td> <td class="line_y_label"></td> <td>{v}</td> </tr>'
        '<tr><td class="line_x" colspan="3"></td></tr>'
        for k, v in fields
    )
    return f"""<html><body><form action="/Campusweb/logout.do"></form><td id="main"> <div id="title"> <h2> 教務情報({kind_title}情報) </h2> </div>
<form name="prtalActionForm" id="kkirForm" method="post" action="/Campusweb/prtlkkir.do">
<input type="hidden" name="buttonName" value=""> <input type="hidden" name="timestamp" value="2000">
<table class="form"><tbody><tr class="label_nodot"> <td>曜日時限</td><td class="line_y_label"></td><td>講義</td><td class="line_y_label"></td>
<td>教員</td><td class="line_y_label"></td><td>教室</td><td class="line_y_label"></td><td>期間</td><td class="line_y_label"></td><td>{date_header}</td></tr>
<tr><td class="line_x" colspan="11"></td></tr>
<tr> {cells} </tr></tbody></table>
<table class="form"><tbody>{rows}</tbody></table>
<input type="button" value="シラバス情報を確認する" onclick="syllabusLink('https://portal.cit.nihon-u.ac.jp/Campusweb/slbssbdr.do?risyunen=2026&amp;semekikn=1&amp;kougicd={code}&amp;syllabuslink=1&amp;LANGUAGE=1')">
</form></td></body></html>"""


DETAIL_CANCEL = _detail(
    "休講",
    ["月４", "デザイン工学", " 山田 一郎<br> ", " 39-301教室<br> ", "４Ｑ", " 12/14 (月) <br> "],
    "休講日",
    [("メッセージ種別", "休講"), ("送信者", "教務課"), ("休講の理由", "公務"), ("補講の実施", "あり"), ("備考", "")],
    "1213027",
)
DETAIL_CHANGE = _detail(
    "時間割変更",
    ["火３", "制御工学Ⅰ", " 佐藤 次郎<br> ", " 37-505教室<br> ", "４Ｑ", " 12/15 (火) <br> 1/19 (火) <br> "],
    "時間割変更日",
    [
        ("メッセージ種別", "時間割変更"),
        ("送信者", "教務課"),
        ("変更後の時間割", "[変更はありません]"),
        ("変更後の教室", " 37-505教室<br> 37-602教室<br> "),
        ("変更後の教員", "[変更はありません]"),
        ("備考", ""),
    ],
    "1212023",
)
DETAIL_MAKEUP = _detail(
    "補講",
    ["木２", "歴史学", " 鈴木 三郎<br> ", " 52-302教室<br> ", "４Ｑ", " 12/22 (火) <br> "],
    "補講日",
    [
        ("メッセージ種別", "補講"),
        ("送信者", "実籾校舎事務課"),
        ("補講を行う時限", " ５時限 "),
        ("補講を行う教室", " 教室なし【教・基】<br> "),
        ("補講を行う教員", "[変更はありません]"),
        ("備考", "休講日時 : 12/10 (木) 2時限分 授業形態 : 「オンデマンド」"),
    ],
    "1101087",
)


def message_row(i: int, msg_id: int, title: str, kind: str, sender: str, received: str, read: str = "") -> str:
    return f"""<tr class="column_even"> <td class="function_bottom"> <input type="checkbox" name="values(messgIds)" value="{msg_id}"> </td>
<td style="font-weight: bold;"> <a href="#" onclick="return selectMsgr({i});"> {title} </a> </td>
<td> {kind} </td> <td> {sender} </td> <td> {received} </td> <td> {read} </td> </tr>"""


def message_list(rows: list[str], total: int, ts: str = "3000") -> str:
    return f"""<html><body><form action="/Campusweb/logout.do"></form><td id="main"><h2> メッセージ受信一覧 </h2>
<form name="wbaseActionForm" id="form" method="post" action="/Campusweb/wbasmgjr.do">
<input type="hidden" name="buttonName" value=""><input type="hidden" name="timestamp" value="{ts}">
<input type="hidden" name="value(pageCount)" value="" id="pageCount"><input type="hidden" name="value(maxCount)" value="" id="maxCount">
<input type="hidden" value="dummy" name="dummy" id="selectButtonName">
<input type="hidden" name="value(selectDetailIndex)" id="selectDetailIndex">
<select name="value(operationMode)"><option value="blank">--</option><option value="dell">削除する</option></select>
<div>1-{len(rows)}件表示/{total}件中</div>
<table id="messglist"><tr class="label"><td><input type="checkbox" id="messgIdAll"></td><td>タイトル</td><td>種別</td><td>送信者</td><td>受信日時</td><td>既読日時</td></tr>
{''.join(rows)}</table></form></td></body></html>"""


def message_detail(title: str, body: str, files: list[tuple[str, str]], students: int | None, ts: str = "4000") -> str:
    file_rows = ""
    for n, (name, fid) in enumerate(files, start=1):
        lead = (
            f'<td class="label" rowspan="{len(files)}"> 添付ファイル </td> <td class="line_y_label" rowspan="{len(files)}"> </td>'
            if n == 1
            else ""
        )
        file_rows += (
            f'<tr> {lead}<td class="label_nodot"> ファイル{n} </td> <td class="line_y_label"> </td><td class="item">'
            f"<a href=\"javascript:doDownload('./filedownload.do?sessionFileId={fid}');\">{name}</a></td></tr>"
        )
    dialog = (
        f'<div id="mgsrsendlistdialog" style="display:none"><div id="gakseListContents"><table><tr><td>学生番号</td><td>氏名</td></tr></table>'
        f"<div>1-5件表示/{students}件中</div></div><div id=\"kyosyListContents\"><div>1-5件表示/600件中</div></div></div>"
        if students is not None
        else ""
    )
    return f"""<html><body><form action="/Campusweb/logout.do"></form><td id="main"><h2> メッセージ受信一覧 </h2>
<form name="wbaseActionForm" id="wbasmgjr" method="post" action="/Campusweb/wbasmgjr.do">
<input type="hidden" name="buttonName" value=""> <input type="hidden" name="timestamp" value="{ts}">
<input type="button" id="back" onclick="return exec('changeStateList',this,null)" value="一覧へ戻る">
<table class="detail"><tbody>
<tr> <td class="label" colspan="3"> 送信者 </td> <td class="line_y_label"> </td> <td class="item"> 学生課 </td> </tr>
<tr> <td class="label" colspan="3"> メッセージ種別 </td> <td class="line_y_label"> </td> <td class="item"> お知らせ </td> </tr>
<tr> <td class="label" colspan="3"> タイトル </td> <td class="line_y_label"> </td> <td class="item"> <font color="red"> </font> {title} </td> </tr>
<tr> <td class="label" colspan="3"> 本文 </td> <td class="line_y_label"> </td> <td class="item"> {body} </td> </tr>
<tr> <td class="label" colspan="3"> ＵＲＬ </td> <td class="line_y_label"> </td> <td class="item"> <a href="https://example.com/x" target="_blank"> https://example.com/x </a> </td> </tr>
{file_rows}
<tr> <td class="label" colspan="3"> 掲示期間 </td> <td class="line_y_label"> </td> <td class="item"> 2026/12/11 (金) 15:41 ～ 2027/03/11 (木) 15:41 </td> </tr>
</tbody></table>
<input type="button" id="deleteButton" value="メッセージを削除する" onclick="deleteConfirm('deleteMessg', this);">
{dialog}
</form></td></body></html>"""
