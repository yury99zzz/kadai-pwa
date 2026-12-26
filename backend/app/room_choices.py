"""教室が「A または B」と分かれる授業で、本人が選んだ教室。

選んだ時の候補の文字列（options）と一緒に持つ。時間割や教室変更で候補が変われば、選択は使われなくなる。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import RoomChoice

SEPARATOR = " または "

Choices = dict[tuple[int, str], str]


def load_choices(db: Session, user_id: int) -> Choices:
    rows = db.execute(select(RoomChoice).where(RoomChoice.user_id == user_id)).scalars()
    return {(r.course_id, r.options): r.room for r in rows}


def apply_choice(choices: Choices, course_id: int, rooms: str, certain: bool) -> tuple[str, bool, list[str]]:
    """(表示する教室, 1つに決まるか, 選び直せる候補) を返す。候補が無ければ空のリスト。"""
    options = rooms.split(SEPARATOR)
    if certain or len(options) < 2:
        return rooms, certain, []
    chosen = choices.get((course_id, rooms))
    if chosen in options:
        return chosen, True, options
    return rooms, certain, options
