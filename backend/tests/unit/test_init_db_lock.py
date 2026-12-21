# File Path: backend/tests/unit/test_init_db_lock.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.2
# Regression test for MS-D34: migrations, partition maintenance and seeding must all run while the advisory lock is
# held, so two processes starting together cannot insert the same seed rows (unique violation that stopped the API
# with exit code 3). Since MS-D131 (M1 follow-up) this sequence is the migration job (run_migration_job, python -m
# app.migrate); the API and the worker no longer run it.

from contextlib import contextmanager

import pytest

from app.db import init_db as init_db_module


class _FakeLockConnection:
    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.options: dict = {}

    def execution_options(self, **options):
        self.options.update(options)
        return self

    def execute(self, statement, params=None):
        sql = str(statement)
        if "pg_advisory_lock" in sql:
            assert self.options.get("isolation_level") == "AUTOCOMMIT"
            self.events.append(f"lock:{params['lock_key']}")
        elif "pg_advisory_unlock" in sql:
            self.events.append(f"unlock:{params['lock_key']}")
        else:  # pragma: no cover - any other statement on the lock connection is a bug
            raise AssertionError(sql)


class _FakeEngine:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    @contextmanager
    def connect(self):
        yield _FakeLockConnection(self.events)


@pytest.fixture
def events(monkeypatch) -> list[str]:
    recorded: list[str] = []
    monkeypatch.setattr(init_db_module, "_migrator_engine", lambda: _FakeEngine(recorded))
    monkeypatch.setattr(init_db_module, "_run_migrations", lambda: recorded.append("migrate"))
    monkeypatch.setattr(
        init_db_module, "ensure_usage_event_partitions", lambda **kwargs: recorded.append(f"partitions:{kwargs['future_months']}")
    )
    monkeypatch.setattr(
        init_db_module, "drop_expired_usage_partitions",
        lambda **kwargs: recorded.append(f"drop_partitions:{kwargs['retention_months']}"),
    )
    monkeypatch.setattr(init_db_module, "_seed", lambda: recorded.append("seed"))
    # M1 S4: the single-tenant check right after the migrations, under the lock. The runtime-role check is no longer
    # part of this job (MS-D131: it is the runtime process's own start, app.db.runtime_roles.start_runtime).
    monkeypatch.setattr(init_db_module, "_check_tenants", lambda: recorded.append("check_tenants"))
    return recorded


def test_whole_migration_job_runs_under_the_advisory_lock(events):
    init_db_module.run_migration_job()
    key = init_db_module._MIGRATION_LOCK_KEY
    assert events == [
        f"lock:{key}", "migrate", "check_tenants", "partitions:3", "drop_partitions:12", "seed", f"unlock:{key}",
    ]


def test_lock_is_released_when_seeding_fails(events, monkeypatch):
    def failing_seed():
        events.append("seed")
        raise RuntimeError("seed failed")

    monkeypatch.setattr(init_db_module, "_seed", failing_seed)
    with pytest.raises(RuntimeError):
        init_db_module.run_migration_job()
    assert events[-2:] == ["seed", f"unlock:{init_db_module._MIGRATION_LOCK_KEY}"]
