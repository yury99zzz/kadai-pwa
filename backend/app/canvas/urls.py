"""課題の共通リンクを生成し、取得元ユーザーの提出物URLを共有しない。"""
from urllib.parse import urlsplit


def assignment_url(url: str | None, course_id: int, assignment_id: str, base_url: str | None = None) -> str | None:
    if not url:
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            return None
        if base_url:
            base = urlsplit(base_url)
            if (parsed.scheme, parsed.netloc.lower()) != (base.scheme, base.netloc.lower()):
                return None
        prefix, _, number = assignment_id.partition(":")
        route = {"assignment": "assignments", "quiz": "quizzes", "discussion_topic": "discussion_topics"}.get(prefix)
        if route and number.isdigit():
            return f"{parsed.scheme}://{parsed.netloc}/courses/{int(course_id)}/{route}/{int(number)}"
        # 未対応のID構成で個人の提出ページへ飛ばさない。
        if "/submissions/" in parsed.path:
            return None
        return url
    except (ValueError, TypeError):
        return None
