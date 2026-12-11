"""大学の授業日程（学年暦）：授業がない日・祝日だけど授業がある日・行事。2026年度分を初期値として入れる。

出典：日本大学生産工学部「令和８年度 授業日程（学部）」
https://www.cit.nihon-u.ac.jp/wp/wp-content/uploads/2026/03/syllabus202603.pdf
"""
from datetime import date

from alembic import op
import sqlalchemy as sa

revision = "0021"
down_revision = "0020"
branch_labels = depends_on = None

D = date

# (開始, 終了, 種類, 名前)。祝日そのものは holidays パッケージで出すので入れない
SEED_2026 = [
    # 祝日（や振替休日）だけど授業を行う日
    (D(2026, 4, 29), D(2026, 4, 29), "class", "昭和の日"),
    (D(2026, 7, 20), D(2026, 7, 20), "class", "海の日"),
    (D(2026, 10, 5), D(2026, 10, 5), "class", "創立記念日の振替休日"),
    (D(2026, 10, 12), D(2026, 10, 12), "class", "スポーツの日"),
    (D(2026, 11, 3), D(2026, 11, 3), "class", "文化の日"),
    (D(2026, 11, 23), D(2026, 11, 23), "class", "勤労感謝の日"),
    # 授業期間中だけど授業がない日（祝日以外）
    (D(2026, 12, 28), D(2027, 1, 8), "no_class", "冬休み"),
    (D(2027, 1, 15), D(2027, 1, 15), "no_class", "授業なし"),
    # 行事（授業の有無は変えない）
    (D(2026, 4, 2), D(2026, 4, 8), "event", "ガイダンス・履修登録"),
    (D(2026, 4, 8), D(2026, 4, 8), "event", "入学式"),
    (D(2026, 4, 11), D(2026, 4, 11), "event", "父母面談会"),
    (D(2026, 5, 16), D(2026, 5, 16), "event", "スポーツ大会"),
    (D(2026, 5, 23), D(2026, 5, 23), "event", "授業予備日"),
    (D(2026, 6, 7), D(2026, 6, 7), "event", "ワールドカフェ"),
    (D(2026, 7, 12), D(2026, 7, 12), "event", "オープンキャンパス"),
    (D(2026, 7, 18), D(2026, 7, 18), "event", "授業予備日"),
    (D(2026, 8, 2), D(2026, 8, 2), "event", "オープンキャンパス"),
    (D(2026, 9, 10), D(2026, 9, 16), "event", "履修登録"),
    (D(2026, 9, 14), D(2026, 9, 16), "event", "ガイダンス"),
    (D(2026, 9, 26), D(2026, 9, 26), "event", "父母面談会"),
    (D(2026, 10, 4), D(2026, 10, 4), "event", "創立記念日"),
    (D(2026, 10, 24), D(2026, 10, 24), "event", "授業予備日"),
    (D(2026, 11, 13), D(2026, 11, 13), "event", "桜泉祭（準備日）"),
    (D(2026, 11, 14), D(2026, 11, 15), "event", "桜泉祭"),
    (D(2026, 11, 16), D(2026, 11, 16), "event", "桜泉祭（片付け）"),
    (D(2026, 11, 17), D(2026, 11, 18), "event", "企業研究会"),
    (D(2026, 12, 12), D(2026, 12, 12), "event", "学術講演会"),
    (D(2026, 12, 19), D(2026, 12, 19), "event", "授業予備日"),
    (D(2027, 2, 4), D(2027, 2, 5), "event", "企業研究会"),
    (D(2027, 2, 18), D(2027, 2, 18), "event", "転科試験・再入学試験"),
    (D(2027, 3, 20), D(2027, 3, 20), "event", "オープンキャンパス"),
    (D(2027, 3, 25), D(2027, 3, 25), "event", "卒業式"),
]


def upgrade():
    table = op.create_table(
        "academic_days",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("title", sa.String(60), nullable=False),
        sa.Column("as_weekday", sa.Integer(), nullable=True),
        sa.CheckConstraint("kind IN ('no_class', 'class', 'event')", name=op.f("ck_academic_days_kind_known")),
        sa.CheckConstraint("start_date <= end_date", name=op.f("ck_academic_days_start_before_end")),
        sa.CheckConstraint(
            "as_weekday IS NULL OR as_weekday BETWEEN 0 AND 4", name=op.f("ck_academic_days_as_weekday_range")
        ),
    )
    op.create_index(op.f("ix_academic_days_start_date"), "academic_days", ["start_date"])
    op.bulk_insert(
        table,
        [
            {"start_date": s, "end_date": e, "kind": k, "title": t, "as_weekday": None}
            for s, e, k, t in SEED_2026
        ],
    )


def downgrade():
    op.drop_index(op.f("ix_academic_days_start_date"), table_name="academic_days")
    op.drop_table("academic_days")
