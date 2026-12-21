# File Path: backend/tests/login_barrier_app.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.2
# Test-only ASGI entry point for tests/test_round7_live.py (M0 audit round 11: V11-1, U11-2). Never imported by the
# application. It serves app.main:app unchanged and adds one deterministic barrier inside POST /auth/login: when the
# arm file exists, the login of LOGIN_BARRIER_EMAIL stops at LOGIN_BARRIER_POINT, a password reset for that account is
# committed on a separate database connection (users.password_hash := LOGIN_BARRIER_NEW_HASH; the trigger raises
# credential_version), and the login then goes on to issue its token. The barrier fires once per arm file.
#   after_verify: right after the stored hash verified (the version was read in the same SELECT);
#   after_commit: right after the first commit of that login (the attestation UPDATE), i.e. just before the token.
# The token must carry the credential_version read with the verified hash, so it is refused after the reset; a login
# that read the version again later would issue a token valid for the new password's version.

import os
import threading
from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.orm import Session

# app.main first: it declares this process an API process (M1 follow-up, MS-D131) before the settings are read.
from app.main import app  # noqa: F401 - served by uvicorn
from app.core.security import security_manager
from app.db.session import engine

BARRIER_EMAIL = os.environ["LOGIN_BARRIER_EMAIL"]
BARRIER_NEW_HASH = os.environ["LOGIN_BARRIER_NEW_HASH"]
BARRIER_POINT = os.environ["LOGIN_BARRIER_POINT"]
ARM_FILE = Path(os.environ["LOGIN_BARRIER_ARM_FILE"])
FIRED_FILE = Path(os.environ["LOGIN_BARRIER_FIRED_FILE"])
POINTS = ("after_verify", "after_commit")
if BARRIER_POINT not in POINTS:
    raise SystemExit(f"LOGIN_BARRIER_POINT must be one of {POINTS}")

_lock = threading.Lock()
_pending = threading.local()
_real_verify = security_manager.verify_password


def _stored_hash() -> str | None:
    with engine.connect() as conn:
        return conn.execute(text("SELECT password_hash FROM users WHERE email = :e"), {"e": BARRIER_EMAIL}).scalar()


def _take_arm() -> bool:
    with _lock:
        if not ARM_FILE.exists():
            return False
        ARM_FILE.unlink()
        return True


def _reset_now(where: str) -> None:
    with engine.begin() as conn:  # its own connection and transaction, committed here
        before = conn.execute(
            text("SELECT credential_version FROM users WHERE email = :e"), {"e": BARRIER_EMAIL}
        ).scalar()
        conn.execute(text("UPDATE users SET password_hash = :h WHERE email = :e"), {"h": BARRIER_NEW_HASH, "e": BARRIER_EMAIL})
        after = conn.execute(
            text("SELECT credential_version FROM users WHERE email = :e"), {"e": BARRIER_EMAIL}
        ).scalar()
    FIRED_FILE.write_text(f"{where} {before} {after}\n", encoding="utf-8")


def _verify_with_barrier(plain_password: str, hashed_password: str) -> bool:
    verified = _real_verify(plain_password, hashed_password)
    if verified and hashed_password == _stored_hash() and _take_arm():
        if BARRIER_POINT == "after_verify":
            _reset_now("after_verify")
        else:
            _pending.armed = True  # fired by the next commit of this request's thread
    return verified


@event.listens_for(Session, "after_commit")
def _after_commit(_session) -> None:
    if getattr(_pending, "armed", False):
        _pending.armed = False
        _reset_now("after_commit")


security_manager.verify_password = _verify_with_barrier
