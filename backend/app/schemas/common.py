# File Path: backend/app/schemas/common.py
# Timestamp: 2026-05-25T12:00:00+08:00
# Version: v0.2

from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field

from app.core.config import invalid_password_characters


def _valid_password_text(value: str) -> str:
    # Round 4 (R9-5): a password with NUL, another control character or a lone surrogate is a 422 here, before it
    # reaches the hash function (passlib refuses NUL with an exception) or UTF-8 encoding (a lone surrogate cannot be
    # encoded); both were HTTP 500. The message never contains the value. Round 6 (M0 audit round 10, T10-3): an
    # unassigned, private-use or post-Unicode-14.0 code point is refused here as well, for every request and role.
    if invalid_password_characters(value):
        raise ValueError(
            "The password contains a control character, an unassigned or private-use Unicode character, or another "
            "invalid character."
        )
    return value


# Every password field of a request (login, register, create and update user).
PasswordText = Annotated[str, Field(min_length=8, max_length=128), AfterValidator(_valid_password_text)]


class APIMessage(BaseModel):
    message: str


class ErrorResponse(BaseModel):
    request_id: str
    error_code: str
    message: str
    retryable: bool = False


class PaginationQuery(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=200)
    sort_by: str = Field(default="id")
    sort_order: str = Field(default="desc", pattern="^(asc|desc)$")
    start_at: datetime | None = None
    end_at: datetime | None = None
    timezone: str = Field(default="UTC")


class PaginationMeta(BaseModel):
    page: int
    page_size: int
    total: int


class ListResponse(BaseModel):
    items: list
    meta: PaginationMeta
