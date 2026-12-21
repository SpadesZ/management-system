# File Path: backend/tests/conftest.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.1
# M1 follow-up (MS-D131): importing app.main or app.worker declares the process a runtime process
# (app.core.config.declare_process), which changes the production settings checks and forbids the migrator's
# engine. Tests run in one pytest process, so every test starts as the default (migrator) kind; a test about a
# runtime process declares it itself.

import pytest

from app.core import config


@pytest.fixture(autouse=True)
def _default_process_kind(monkeypatch):
    monkeypatch.setattr(config, "_process_kind", config.PROCESS_MIGRATOR)
    yield
