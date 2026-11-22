"""取得したシラバス（scripts/ のブラウザ用の取得で貯めた *.jsonl.gz）を DB に取り込む。運営者が使う。

  python -m app.syllabus_import syllabus_part01.jsonl.gz syllabus_part02.jsonl.gz ...
  （Docker では: docker compose exec backend python -m app.syllabus_import /data/syllabus/*.jsonl.gz）

1 行 = {"code","year","sem","crclm","list":[一覧の行の文字],"html":"詳細ページの HTML"}。
同じ (年度, 講義コード) は上書きする（取り直しても重複しない）。壊れた行・読めない行は数えて飛ばし、
最後に件数を出す。大学の ID・パスワードもセッションも、このファイルには入っていない。
"""

from __future__ import annotations

import gzip
import json
import logging
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import SyllabusCourse
from .syllabus import fts_put
from .syllabus_parse import SyllabusParseError, parse_syllabus_html

logger = logging.getLogger(__name__)


@dataclass
class ImportResult:
    read: int = 0
    added: int = 0
    updated: int = 0
    failed: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return f"読んだ={self.read} 追加={self.added} 更新={self.updated} 失敗={len(self.failed)}"


def iter_records(paths: Iterable[Path]) -> Iterator[dict]:
    for path in paths:
        opener = gzip.open if str(path).endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8") as f:  # type: ignore[operator]
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except ValueError:
                    # 途中で止まって切れた最後の行
                    logger.warning("読めない行を飛ばした: %s", path)


def import_records(db: Session, records: Iterable[dict], now: datetime | None = None, batch: int = 100) -> ImportResult:
    now = now or datetime.now(timezone.utc)
    result = ImportResult()
    pending = 0
    for rec in records:
        result.read += 1
        label = f"{rec.get('year')}:{rec.get('code')}"
        try:
            parsed = parse_syllabus_html(str(rec["html"]), list_cells=list(rec.get("list") or []))
        except (SyllabusParseError, KeyError) as e:
            result.failed.append(f"{label} {e}")
            continue
        cols = parsed.columns()
        row = db.execute(
            select(SyllabusCourse).where(SyllabusCourse.year == parsed.year, SyllabusCourse.code == parsed.code)
        ).scalar_one_or_none()
        if row is None:
            row = SyllabusCourse(**cols, fetched_at=now)
            db.add(row)
            result.added += 1
        else:
            for k, v in cols.items():
                setattr(row, k, v)
            row.fetched_at = now
            result.updated += 1
        db.flush()
        fts_put(db, row)
        pending += 1
        if pending >= batch:
            db.commit()
            pending = 0
    db.commit()
    return result


def main(argv: list[str]) -> int:
    if not argv:
        print("使い方: python -m app.syllabus_import <ファイル.jsonl.gz>...", file=sys.stderr)
        return 2
    from .db import SessionLocal

    paths = [Path(a) for a in argv]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        print("ファイルが無い:", ", ".join(missing), file=sys.stderr)
        return 2
    with SessionLocal() as db:
        result = import_records(db, iter_records(paths))
    print(result.summary())
    for f in result.failed[:20]:
        print("  失敗:", f)
    return 1 if result.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
