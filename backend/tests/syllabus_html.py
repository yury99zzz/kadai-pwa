"""テスト用に、Campusmate のシラバス詳細ページと同じ構造の HTML を組み立てる。"""

from __future__ import annotations


def page(
    code: str = "1232018",
    year: int = 2026,
    name: str = "構造力学及び演習Ⅱ",
    teachers: tuple[str, ...] = ("澤野　利章", "野口　博之"),
    term: str = "第３クォーター",
    slots: tuple[str, ...] = ("第３クォーター 火曜日 １時限", "第３クォーター 火曜日 ２時限"),
    dept: str = "生産工学部　土木工学科",
    grade: str = "２年",
    purpose: str = "不静定構造解析理論を修得する。<br>演習を行う。",
    plan: tuple[tuple[str, str, str], ...] = (("第1回", "澤野　利章", "【授業内容】不静定構造"), ("第2回", "野口　博之", "【授業内容】解法")),
    textbooks: tuple[tuple[str, str, str], ...] = (("『テキスト』", "", ""),),
    extra_label: str = "利用システム名・クラスコード・ＵＲＬ",
    extra_value: str = "Canvas LMS",
    contact: str = "澤野（E-mail：sawano@example.ac.jp）",
) -> str:
    head_rows = [
        ("開講年度", str(year)), ("授業コード", code), ("学期", term),
        ("時間割", "<br>".join(slots)), ("科目名", name), ("科目名（英字）", "Structural Mechanics II"),
        ("担当者", "<br>".join(teachers)), ("学部・学科等", dept), ("学年", grade), ("単位数", "3"),
    ]
    head = "".join(
        f'<tr><td class="label_kougi">{k}</td><td class="line_y_label"></td><td class="kougi">{v}</td></tr><tr><td class="line_x"></td></tr>'
        for k, v in head_rows
    )

    def section(label: str, inner: str) -> str:
        return (
            f'<tr><td>{label}</td><td class="line_y_label"></td><td><table><tr><td>{inner}</td></tr></table></td></tr>'
            '<tr><td class="line_x"></td></tr>'
        )

    plan_html = "".join(
        f"<tr><td>{no}</td><td>{t}</td><td>{b}</td></tr>" for no, t, b in plan
    )
    book_html = (
        "<tr><td>No</td><td>タイトル</td><td>出版社</td><td>備考</td><td>ISBN</td><td>著者名</td></tr>"
        + "".join(f"<tr><td>{i}.</td><td>{t}</td><td>{pub}</td><td></td><td>{isbn}</td><td></td></tr>" for i, (t, pub, isbn) in enumerate(textbooks, 1))
    )
    body = (
        section("授業の目的と概要", purpose)
        + section("授業科目の教育課程内の位置づけと水準", "DP3-2 に対応")
        + section("到達目標", "不静定構造について理解する。")
        + section("成績評価方法", "小テスト 50%")
        + section("履修上の注意・<br>学修上の助言", "学生証を持参のこと")
        + section(extra_label, extra_value)
        + section("事前学修と<br>事後学修<br>及び授業内容", f'<table class="syllkmok">{plan_html}</table>')
        + section("教科書", f'<table class="syllkmok">{book_html}</table>')
        + section("参考書", f'<table class="syllkmok">{book_html.replace("『テキスト』", "『参考書』")}</table>')
        + section("教員連絡先", contact)
    )
    # 外側の 1 つの表（実際のページと同じ）。script・style は取り除いた後の姿
    return (
        '<table class="outer"><tr><td>'
        f'<table class="syllabus_detail">{head}</table>'
        f'<table class="syllabus_detail">{body}</table>'
        "</td></tr></table>"
    )
