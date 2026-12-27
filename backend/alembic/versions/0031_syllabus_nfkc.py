"""Rebuild only the syllabus search index."""
from alembic import op
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.syllabus import body_text, fts_put

revision = "0031"
down_revision = "0030"


def _rebuild(normalized: bool) -> None:
    extra = ", dept, grade UNINDEXED, original UNINDEXED" if normalized else ""
    op.execute("DROP TABLE IF EXISTS syllabus_fts")
    op.execute(f"CREATE VIRTUAL TABLE syllabus_fts USING fts5(name, teachers, body{extra}, tokenize='trigram')")
    with Session(bind=op.get_bind()) as db:
        # 後の移行でモデルに列が増えても動くように、ORM のモデルは使わずに読む
        for row in db.execute(text("SELECT * FROM syllabus_courses")).all():
            if normalized:
                fts_put(db, row)
            else:
                db.execute(
                    text("INSERT INTO syllabus_fts(rowid, name, teachers, body) VALUES (:id, :n, :t, :b)"),
                    dict(id=row.id, n=f"{row.name} {row.name_en} {row.code}", t=row.teachers, b=body_text(row)),
                )
        db.commit()


def upgrade() -> None:
    _rebuild(True)


def downgrade() -> None:
    _rebuild(False)
