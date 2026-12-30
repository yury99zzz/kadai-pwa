"""API のリクエスト・レスポンスの形（spec「API設計」）。

他のメンバーの提出状況や名前は絶対に含めない。
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator



class DeviceLoginIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)


class AdminViewLogOut(BaseModel):
    id: int
    target_name: str
    kind: str
    created_at: datetime


class DeviceCodeOut(BaseModel):
    code: str
    expires_at: datetime


class MeOut(BaseModel):
    id: int
    display_name: str
    is_admin: bool
    textbook_allowed: bool
    notify_24h: bool
    notify_3h: bool
    notify_1h: bool
    notify_new: bool
    notify_feedback: bool
    notify_patch: bool
    notify_calendar: bool
    quiz_auto_submit: bool
    quiz_auto_available: bool
    # 小テストの自分の回答を「みんなの回答」に出すか。available は機能がこのサーバーで有効か
    quiz_share_answers: bool = False
    quiz_share_available: bool = False
    quiz_data_consent: bool = False
    quiz_consent_available: bool = False
    quiz_consent_required: bool = False
    quiet_start: int
    quiet_end: int
    course_count: int
    push_count: int
    # true の間は、Canvas と連携する画面だけを出す
    canvas_required: bool = False


class MePatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=32)
    notify_24h: bool | None = None
    notify_3h: bool | None = None
    notify_1h: bool | None = None
    notify_new: bool | None = None
    notify_feedback: bool | None = None
    notify_patch: bool | None = None
    quiz_auto_submit: bool | None = None
    quiz_share_answers: bool | None = None
    quiz_data_consent: bool | None = None
    quiz_consent_version: int | None = Field(default=None, strict=True)
    notify_calendar: bool | None = None
    quiet_start: int | None = Field(default=None, ge=0, le=23)
    quiet_end: int | None = Field(default=None, ge=0, le=23)


class SessionOut(BaseModel):
    """ログインしている端末。"""

    id: int
    device: str
    created_at: datetime
    last_seen_at: datetime | None = None
    is_current: bool = False


class CourseSlotOut(BaseModel):
    """時間割の 1 コマ。教室は「39号館302」や「53号館101 または 53号館102」の形で入る。"""

    slot: str  # 月3 / 集中 など
    rooms: str
    # 教室が 1 つに決まるか。False は複数の候補（班などで分かれる）か未定
    certain: bool
    # 本人が選べる候補（分かれる授業だけ）
    options: list[str] = []


class CourseOut(BaseModel):
    id: int
    name: str
    selected: bool
    # 「2026年度 3Q」など。学科の連絡用などは None
    term_label: str | None = None
    # 今のQの授業か / 終わったQ・前年度以前か（画面で折りたたむ）
    is_current: bool = False
    is_past: bool = False
    # 学部時間割から引いた曜日時限と教室（講義コードで照合）。見つからなければ空
    timetable: list[CourseSlotOut] = []
    # シラバスを開くための年度と講義コード（時間割に見つかったときだけ）
    syllabus_year: int | None = None
    syllabus_code: str | None = None


class WeekCellOut(BaseModel):
    """週の時間割表の 1 コマ。同じ曜日・時限に複数の科目があれば複数並ぶ（別のQ・選択の重なり）。"""

    course_id: int
    name: str
    rooms: str
    certain: bool
    # 本人が選べる候補（分かれる授業だけ）
    options: list[str] = []
    teachers: str = ""
    year: int | None = None
    code: str | None = None
    # 大学ポータルの教室変更で、次の授業の教室が変わっている
    room_changed: bool = False
    # これからの休講・補講・教室変更の注記（例：「12/14(月) 休講」）
    notes: list[str] = []


class WeekPeriodOut(BaseModel):
    no: int
    start: str
    end: str


class WeekUnscheduledOut(BaseModel):
    """曜日・時限で表せない授業（集中講義など）。"""

    course_id: int
    name: str
    period_text: str
    rooms: str


class WeekTimetableOut(BaseModel):
    year: int | None
    quarter: int
    # 今のQ（休みの間は次に始まるQ）。取れなければ None
    current_quarter: int | None
    weekdays: list[str]
    periods: list[WeekPeriodOut]
    # cells[曜日の index][時限 - 1]。空のマスは []
    cells: list[list[list[WeekCellOut]]]
    unscheduled: list[WeekUnscheduledOut] = []
    # 時間割が見つからなかった（選択中の）コースの数。表示の注意に使う
    missing_count: int = 0


class SyllabusItemOut(BaseModel):
    """シラバス検索の 1 件。本文は出さず、抜粋（検索語の前後）だけ。"""

    year: int
    code: str
    name: str
    name_en: str = ""
    teachers: str = ""
    dept: str = ""
    grade: str = ""
    credits: str = ""
    term_text: str = ""
    slots_text: str = ""
    snippet: str = ""


class SyllabusSearchOut(BaseModel):
    total: int
    items: list[SyllabusItemOut]


class SyllabusPlanItem(BaseModel):
    no: str = ""
    teacher: str = ""
    body: str = ""


class SyllabusDetailOut(SyllabusItemOut):
    purpose: str = ""
    position: str = ""
    goals: str = ""
    grading: str = ""
    notes: str = ""
    plan: list[SyllabusPlanItem] = []
    textbooks: list[dict[str, str]] = []
    references: list[dict[str, str]] = []
    contact: str = ""
    extra: dict[str, str] = {}
    # 学部時間割の教室（講義コードで照合）。見つからなければ空
    classrooms: list[CourseSlotOut] = []


class SyllabusFiltersOut(BaseModel):
    depts: list[str]
    grades: list[str]
    count: int


class CoursesIn(BaseModel):
    course_ids: list[int]


class AssignmentOut(BaseModel):
    id: str
    course_id: int
    course_name: str
    type: str
    title: str
    due_at: datetime | None
    unlock_at: datetime | None
    html_url: str | None
    form_urls: list[str]
    done: bool
    # Canvas の提出状況から自動で付いた提出済み（画面に「Canvasで提出済み」と出す）
    done_by_canvas: bool = False
    # 手で提出済みにしたのに Canvas では未提出のまま（出したつもり）
    canvas_unsubmitted: bool = False
    muted: bool
    # 終わったQ・前年度以前のコースの課題か（画面で折りたたむ。データは消さない）
    is_past: bool = False
    # 小テストの種類。new（New Quizzes）/ classic（クラシッククイズ）。小テストでなければ、またはまだ分からなければ None
    quiz_kind: str | None = None


class AssignmentDetailOut(AssignmentOut):
    quiz_version: int = 0
    canvas_updated_at: datetime | None = None
    description: str | None
    # ファイルのアップロードで提出する課題か（アプリから PDF を提出できるか）。まだ分からなければ None
    accepts_upload: bool | None = None


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=1)
    p256dh: str = Field(min_length=1)
    auth: str = Field(min_length=1)
    user_agent: str | None = None


class PushSubscriptionDeleteIn(BaseModel):
    endpoint: str = Field(min_length=1)


# --- 運用者向け ---


class AdminStatusOut(BaseModel):
    last_sync_at: datetime | None
    last_sync_age_sec: int | None
    last_error: str | None
    last_error_at: datetime | None
    fail_count: int
    interval_sec: int
    token_invalid: bool
    user_count: int
    push_count: int
    course_count: int
    assignment_count: int
    # Canvas 連携している人数と、切れている人数（誰かは出さない）
    canvas_linked_count: int = 0
    canvas_invalid_count: int = 0
    # 運用者（.env）のトークンの期限
    admin_token_expires_at: datetime | None = None
    # 運用者のトークンを最後に自動で延ばした時刻
    admin_token_last_extended_at: datetime | None = None
    # 期限の自動延長の止め弁（.env の TOKEN_AUTO_EXTEND_ENABLED。false なら全員分が止まる）
    token_auto_extend_enabled: bool = True
    # 運用者のトークンの延長がうまくいっていない理由（None=正常 / denied / error）
    admin_token_extend_state: str | None = None


class TimetableStatusOut(BaseModel):
    """学部時間割の取り込み状況（運用者向け）。"""

    enabled: bool
    year: int | None = None
    last_ok_at: datetime | None = None
    last_check_at: datetime | None = None
    last_error: str | None = None
    last_error_at: datetime | None = None
    fail_count: int = 0
    next_retry_at: datetime | None = None
    auth_invalid: bool = False
    # 直近の反映の件数（year / total / added / removed / changed / suspicious）
    last_summary: dict | None = None
    row_count: int = 0
    active_row_count: int = 0
    # まだ通知判定にかけていない変更の数
    pending_change_count: int = 0


class TimetableSyncOut(BaseModel):
    status: str  # ok / unchanged / failed / auth_invalid
    message: str = ""
    summary: dict | None = None


class AdminCourseOut(BaseModel):
    id: int
    name: str
    course_code: str | None
    display_name: str | None
    is_hidden: bool
    is_default: bool
    is_active: bool
    selected_count: int
    term_label: str | None = None
    is_current: bool = False
    # 終わったQ・前年度以前のコースか（管理画面で折りたたむ）
    is_past: bool = False


class AdminCoursePatch(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    is_hidden: bool | None = None


class AdminDeviceOut(BaseModel):
    kind: str
    last_seen_at: datetime
    app_version: str | None = None


class AdminAttentionOut(BaseModel):
    user_id: int
    display_name: str
    problems: list[str]


class AdminScheduledOut(BaseModel):
    user_id: int
    display_name: str
    title: str
    submit_at: datetime
    status: str
    error: str | None = None


class AdminQuizProblemOut(BaseModel):
    user_id: int
    display_name: str
    title: str
    created_at: datetime
    status: str


class AdminHealthOut(BaseModel):
    problems: list[str]
    attention: list[AdminAttentionOut]
    scheduled: list[AdminScheduledOut]
    quiz_problems: list[AdminQuizProblemOut]
    backup_last_ok_at: datetime | None
    backup_full_ok_at: datetime | None
    materials_bytes: int
    materials_max_bytes: int


class AdminUserOut(BaseModel):
    id: int
    display_name: str
    is_admin: bool
    textbook_allowed: bool
    created_at: datetime
    last_seen_at: datetime | None
    push_count: int
    # 最後に通知が届いた日時（どの端末でも）。一度も届いていなければ None
    last_push_at: datetime | None = None
    course_ids: list[int]
    # Canvas と連携しているか（連携していれば運用者が学籍番号などを確認できる）
    canvas_linked: bool = False
    # 連携の状態: ok（使える）/ invalid（切れている）。連携していなければ None
    canvas_status: str | None = None
    # トークンの期限（Canvas が教えてくれた場合だけ）
    canvas_expires_at: datetime | None = None
    # 期限の自動延長：本人のオン／オフ、最後に延ばした時刻、うまくいっていない理由
    canvas_auto_extend: bool = True
    canvas_last_extended_at: datetime | None = None
    canvas_extend_state: str | None = None
    # 小テストの自動提出：本人のオン／オフと、今このサーバーでその人が使えるか（止め弁・運用者限定）
    quiz_auto_submit: bool = False
    quiz_auto_available: bool = False
    devices: list[AdminDeviceOut] = []
    sync_last_at: datetime | None = None
    sync_fail_count: int = 0
    sync_error: str | None = None
    problems: list[str] = []


class AdminCanvasProfileOut(BaseModel):
    """運用者が確認する、連携メンバー本人の Canvas profile（spec「セキュリティ・プライバシー」の運用者向け例外）。

    本人のトークンで users/self/profile を取るだけで、DB には保存しない
    """

    user_id: int
    display_name: str
    canvas_name: str | None = None
    student_id: str | None = None
    login_id: str | None = None
    email: str | None = None
    # 一覧確認で、その人だけ取得に失敗した時の理由（単体確認ではHTTPエラーにするのでNone）
    error: str | None = None


class QuarterPeriodOut(BaseModel):
    year: int
    quarter: int
    start_date: date
    end_date: date


class QuarterPeriodIn(BaseModel):
    quarter: int = Field(ge=1, le=4)
    start_date: date
    end_date: date


class QuarterYearIn(BaseModel):
    """1年度分の4つのQの期間。年度ごとにまとめて入れ替える。"""

    year: int = Field(ge=2020, le=2100)
    periods: list[QuarterPeriodIn] = Field(min_length=4, max_length=4)


class CurrentQuarterOut(BaseModel):
    year: int
    quarter: int
    start_date: date
    end_date: date
    # 来年度が未入力で、前年の月日から推定している
    estimated: bool


class QuartersOut(BaseModel):
    periods: list[QuarterPeriodOut]
    current: CurrentQuarterOut | None
    next_year_entered: bool


class CanvasLinkOut(BaseModel):
    """自分の Canvas 連携の状態。トークンは含めない。"""

    # 連携機能が使えるか（CANVAS_TOKEN_KEY が設定されているか）
    available: bool
    linked: bool
    # ok / invalid（切れた）
    status: str | None
    linked_at: datetime | None
    # 連携直後の初回取得が終わったか（画面で「取得中…」を出す）
    initial_synced: bool
    last_sync_at: datetime | None
    # トークンの期限（期限なし・まだ読めていなければ None）
    expires_at: datetime | None = None
    # 期限の自動延長：本人のオン／オフ（初期値オン）、最後に延ばした時刻、うまくいっていない理由
    # （None=正常 / denied=このトークンでは更新できない / error=一時的な失敗）
    auto_extend: bool = True
    last_extended_at: datetime | None = None
    extend_state: str | None = None
    # 運用者は .env のトークンで提出などができる（連携しなくてよい）
    admin_token: bool = False
    # トークンを発行する Canvas の設定ページ
    token_page_url: str | None


class CanvasRefreshOut(BaseModel):
    refreshed: bool


class SubmitOut(BaseModel):
    submitted_files: int
    submitted_at: datetime


class SubmittedFileOut(BaseModel):
    name: str
    size: int | None


class SubmissionCommentOut(BaseModel):
    author: str
    comment: str
    created_at: datetime | None


class MySubmissionOut(BaseModel):
    """Canvas での自分の提出（本人の分だけ）。見られない時は available が偽。"""

    available: bool
    submitted_at: datetime | None = None
    attempt: int | None = None
    files: list[SubmittedFileOut] = []
    # 採点結果（公開されている時だけ）
    grade: str | None = None
    score: float | None = None
    graded: bool = False
    comments: list[SubmissionCommentOut] = []


class QuizAttemptsOut(BaseModel):
    """受験回数。unlimited が真なら回数制限なし。"""

    unlimited: bool = False
    max: int | None = None
    completed: int | None = None
    remaining: int | None = None
    # 次の受験まで待つ秒数（待機時間がある設定の時だけ）
    cooling_seconds: int | None = None


class QuizInfoOut(BaseModel):
    """小テストの受験前の条件（読み取りだけ。受験は始めない）。読めなかった時は available が偽。"""

    kind: str  # new / classic
    available: bool
    # 読めなかった理由: locked（ロック中・期間外で起動できない）/ unavailable（読めなかった）/ no_token（連携がない）。
    # classic で locked_for_user の時は、条件は読めて reason が locked になる
    reason: str | None = None
    unlock_at: datetime | None = None
    lock_at: datetime | None = None
    due_at: datetime | None = None
    status: str | None = None
    quiz_type: str | None = None
    points_possible: float | None = None
    question_count: int | None = None
    attempts: QuizAttemptsOut | None = None
    time_limit_seconds: int | None = None
    allow_backtracking: bool | None = None
    one_at_a_time: bool | None = None
    access_code_required: bool | None = None
    # IP 制限の有無だけ（許可されているかはサーバーから見た値で、本人の端末とは別なので出さない）
    ip_restricted: bool | None = None
    multiple_session_detection: bool | None = None
    # アプリ内で受けられるか（機能が有効で、v1 の対象の設定の時だけ true）。受けられない理由は in_app_reason（画面に出す文言）
    in_app: bool = False
    in_app_reason: str | None = None


class CanvasOpenOut(BaseModel):
    """ログイン済みの直リンク。保存・ログ出力しない。1回限りで短時間で切れる。"""

    url: str


class MaterialOut(BaseModel):
    id: int
    name: str
    size: int | None
    content_type: str | None
    updated_at: datetime | None
    # 先生がロックしている・公開前で取り出せない
    locked: bool
    # この資料のバックアップがサーバーにあれば、その ID（Canvas を通さず速く開ける）
    backup_id: int | None = None


class MaterialGroupOut(BaseModel):
    """モジュール（講義ごと）か「その他のファイル」。"""

    name: str
    files: list[MaterialOut]


class UnblockedOut(BaseModel):
    """目隠しを外した版（解答表示版）。id は元の Canvas のファイルID。"""

    id: int
    name: str
    size: int | None
    updated_at: datetime


class BackupOut(BaseModel):
    """サーバーにバックアップした授業資料（先生がロックしても見られる）。id はバックアップの ID。"""

    id: int
    name: str
    size: int
    backed_up_at: datetime


class LatestMaterialOut(BaseModel):
    """コースごとの、いちばん新しく保存した資料（授業タブにすぐ開ける1件として出す）。"""

    course_id: int
    id: int
    name: str
    backed_up_at: datetime


class MaterialsOut(BaseModel):
    """コースの授業資料。見られない時は available が偽で、理由を reason に入れる。

    解答表示版（unblocked）は Canvas と連携していなくても、そのコースを選んでいれば見られる。
    """

    available: bool
    reason: str | None = None
    groups: list[MaterialGroupOut] = []
    unblocked: list[UnblockedOut] = []
    backups: list[BackupOut] = []


class ScheduleOut(BaseModel):
    """予約提出の状態。ファイルの中身は返さない（名前だけ）。"""

    # none（予約なし）/ pending / submitting / done / failed / cancelled
    status: str
    submit_at: datetime | None = None
    attempts: int = 0
    last_error: str | None = None
    finished_at: datetime | None = None
    file_names: list[str] = []


class QuizLaunchOut(BaseModel):
    """アプリ内で小テストを受けるための起動情報。トークンを含むので保存・ログ出力しない（no-store）。

    受験は始まっていない（受験の開始は画面が PATCH を呼んだ時）。
    """

    lti_origin: str
    access_token: str
    account_uuid: str
    participant_session_id: str
