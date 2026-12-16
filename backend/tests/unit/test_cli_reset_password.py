# File Path: backend/tests/unit/test_cli_reset_password.py
# Timestamp: 2026-12-16T12:00:00+08:00
# Version: v0.1
# The reset-password CLI (recovery path of root-cause fix RC-B): reads the password from standard input, applies
# the password policy, audits the change and never prints the password. The real-database run is in
# tests/test_account_password_policy_live.py. Needs no services.

import io
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture()
def cli(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    from app import cli as module

    return module


class FakeSession:
    def __init__(self, users):
        self.users = users
        self.added = []
        self.committed = False
        self.closed = False

    def scalars(self, _statement):
        return SimpleNamespace(all=lambda: list(self.users))

    def add(self, item):
        self.added.append(item)

    def commit(self):
        self.committed = True

    def close(self):
        self.closed = True


def _user(**overrides):
    values = {"id": 7, "email": "ops@example.com", "name": "Ops Person", "password_hash": "old", "role": "ADMIN",
              "status": "ACTIVE"}
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.parametrize("weak", ["Batman-2026!", "admin123", "ChangeThisPassword!", "Summer2026!!", "OpsPerson-1"])
def test_weak_password_is_refused_and_nothing_changes(cli, monkeypatch, weak):
    session = FakeSession([_user()])
    monkeypatch.setattr(cli, "SessionLocal", lambda: session)
    out, err = io.StringIO(), io.StringIO()
    assert cli.reset_password("ops@example.com", weak, out=out, err=err) == 1
    assert session.users[0].password_hash == "old"
    assert not session.committed and not session.added and session.closed
    assert "Refused:" in err.getvalue() and weak not in out.getvalue() + err.getvalue()


def test_strong_password_is_set_and_audited(cli, monkeypatch):
    session = FakeSession([_user()])
    monkeypatch.setattr(cli, "SessionLocal", lambda: session)
    out, err = io.StringIO(), io.StringIO()
    new_password = "k8#Lq2!vZp9@Rm-71"
    assert cli.reset_password("OPS@example.com", new_password, out=out, err=err) == 0
    assert session.committed
    assert session.users[0].password_hash.startswith("$2")
    (audit,) = session.added
    assert (audit.action, audit.source, audit.resource_id) == ("USER_PASSWORD_RESET", "CLI", "7")
    assert new_password not in out.getvalue() + err.getvalue() + repr(audit.metadata_json)


def test_unknown_email_is_refused(cli, monkeypatch):
    session = FakeSession([])
    monkeypatch.setattr(cli, "SessionLocal", lambda: session)
    err = io.StringIO()
    assert cli.reset_password("nobody@example.com", "k8#Lq2!vZp9@Rm-71", out=io.StringIO(), err=err) == 1
    assert "No account" in err.getvalue()


def test_password_is_read_from_standard_input_without_the_newline(cli):
    assert cli._read_new_password(io.StringIO("k8#Lq2!vZp9@Rm\n")) == "k8#Lq2!vZp9@Rm"
    assert cli._read_new_password(io.StringIO("")) == ""


def _run_cli(args, stdin, app_env="development"):
    env = {key: value for key, value in os.environ.items() if key not in {"APP_ENV", "DATABASE_URL"}}
    env.update({"APP_ENV": app_env, "PYTHONPATH": str(BACKEND_DIR),
                "DATABASE_URL": "postgresql+psycopg2://llm_finops:llm_finops@127.0.0.1:1/llm_finops"})
    return subprocess.run([sys.executable, "-m", "app.cli", *args], cwd=BACKEND_DIR, env=env, input=stdin,
                          capture_output=True, text=True, timeout=120)


def test_cli_usage_errors_and_empty_input():
    assert _run_cli([], "").returncode == 2
    assert _run_cli(["reset-password"], "").returncode == 2  # --email is required
    result = _run_cli(["reset-password", "--email", "a@example.com"], "")
    assert result.returncode == 1 and "No password was given" in result.stderr


def test_cli_refuses_unsafe_production_settings_like_every_entry_point():
    result = _run_cli(["reset-password", "--email", "a@example.com"], "k8#Lq2!vZp9@Rm\n", app_env="production")
    assert result.returncode == 1
    assert "Refusing to start with APP_ENV='production'" in result.stderr
    assert "Traceback" not in result.stdout + result.stderr
