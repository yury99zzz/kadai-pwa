"""API のリクエスト・レスポンスの形（spec「API設計」）。

他のメンバーの提出状況や名前は絶対に含めない。
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class RegisterIn(BaseModel):
    invite_code: str = Field(min_length=1, max_length=32)
    display_name: str = Field(min_length=1, max_length=32)

    @field_validator("display_name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("表示名を入れてください")
        return v


class DeviceLoginIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)


class DeviceCodeOut(BaseModel):
    code: str
    expires_at: datetime


class MeOut(BaseModel):
    id: int
    display_name: str
    is_admin: bool
    notify_24h: bool
    notify_3h: bool
    notify_1h: bool
    notify_new: bool
    quiet_start: int
    quiet_end: int
    course_count: int
    push_count: int


class MePatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=32)
    notify_24h: bool | None = None
    notify_3h: bool | None = None
    notify_1h: bool | None = None
    notify_new: bool | None = None
    quiet_start: int | None = Field(default=None, ge=0, le=23)
    quiet_end: int | None = Field(default=None, ge=0, le=23)


class CourseOut(BaseModel):
    id: int
    name: str
    selected: bool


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
    muted: bool


class AssignmentDetailOut(AssignmentOut):
    description: str | None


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


class AdminCourseOut(BaseModel):
    id: int
    name: str
    course_code: str | None
    display_name: str | None
    is_hidden: bool
    is_default: bool
    is_active: bool
    selected_count: int


class AdminCoursePatch(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    is_hidden: bool | None = None
    is_default: bool | None = None


class AdminUserOut(BaseModel):
    id: int
    display_name: str
    is_admin: bool
    created_at: datetime
    last_seen_at: datetime | None
    push_count: int
    course_ids: list[int]


class InviteOut(BaseModel):
    code: str
    expires_at: datetime | None
    max_uses: int | None
    used_count: int
    revoked: bool


class InviteIn(BaseModel):
    expires_in_days: int | None = Field(default=14, ge=1, le=365)
    max_uses: int | None = Field(default=None, ge=1, le=1000)
