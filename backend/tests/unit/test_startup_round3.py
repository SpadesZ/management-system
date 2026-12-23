# File Path: backend/tests/unit/test_startup_round3.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.2
# Round 3 of the S1 root-cause fix (M0 audit round 8): credential provenance (O8-1), the credential_version trigger
# repeated at startup (P8-5) and the markers that place a schema without alembic_version (P8-6). Needs no services;
# the database behaviour is covered by tests/test_round3_live.py.

import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core import credential_provenance
from app.core.config import PASSWORD_POLICY_VERSION, PRODUCTION_ENVS, Settings
from app.core.credential_provenance import (
    CREDENTIAL_NOT_SET_IN_PRODUCTION,
    credential_provenance_problem,
    mark_credentials_set,
    record_credential_write,
    set_in_production,
)
from app.db import init_db, seed

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _script_directory() -> ScriptDirectory:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return ScriptDirectory.from_config(cfg)


def _settings(env: str) -> SimpleNamespace:
    probe = Settings.model_construct(app_env=env)
    return SimpleNamespace(normalized_env=probe.normalized_env, is_production_like=probe.is_production_like)


def _user(**values) -> SimpleNamespace:
    return SimpleNamespace(credential_env=values.get("env"), credential_policy_version=values.get("version"))


# --- O8-1: provenance -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("env", ["production", "staging", "prod", " Production "])
def test_a_production_like_process_records_its_environment_and_the_policy_version(env):
    user = _user()
    mark_credentials_set(user, _settings(env))
    assert user.credential_env in PRODUCTION_ENVS
    assert user.credential_policy_version == PASSWORD_POLICY_VERSION
    assert set_in_production(user)
    assert credential_provenance_problem(user) is None


@pytest.mark.parametrize("env", ["development", "dev", "local", "test"])
def test_a_development_process_records_no_policy_version_and_is_not_trusted_in_production(env):
    user = _user(env="production", version=PASSWORD_POLICY_VERSION)
    mark_credentials_set(user, _settings(env))
    assert user.credential_env not in PRODUCTION_ENVS
    assert user.credential_policy_version is None
    assert credential_provenance_problem(user) == CREDENTIAL_NOT_SET_IN_PRODUCTION


@pytest.mark.parametrize("env", [None, "", "Production", "unknown", 1])
def test_unknown_provenance_is_not_trusted(env):
    assert credential_provenance_problem(_user(env=env)) == CREDENTIAL_NOT_SET_IN_PRODUCTION


@pytest.mark.parametrize(
    "env, inserted, password_changed, role_changed, expected",
    [
        # insert and password change: always recorded
        ("production", True, True, True, "production"),
        ("development", True, True, True, "development"),
        ("production", False, True, False, "production"),
        ("development", False, True, False, "development"),
        # a role change outside production: the rights were set where anyone could act as an administrator
        ("development", False, False, True, "development"),
        # a role change in production keeps the provenance (a password set elsewhere stays untrusted)
        ("production", False, False, True, "untouched"),
        # any other update keeps it
        ("production", False, False, False, "untouched"),
        ("development", False, False, False, "untouched"),
    ],
)
def test_which_writes_record_provenance(monkeypatch, env, inserted, password_changed, role_changed, expected):
    monkeypatch.setattr(credential_provenance, "get_settings", lambda: _settings(env))
    user = _user(env="untouched", version=7)
    record_credential_write(user, inserted=inserted, password_changed=password_changed, role_changed=role_changed)
    assert user.credential_env == expected


def test_the_user_model_has_the_provenance_columns_and_mapper_events():
    from sqlalchemy import event

    from app.models import entities

    columns = entities.User.__table__.columns
    assert columns["credential_env"].nullable and columns["credential_policy_version"].nullable
    assert event.contains(entities.User, "before_insert", entities._user_credentials_inserted)
    assert event.contains(entities.User, "before_update", entities._user_credentials_updated)


def test_the_provenance_migration_follows_the_credential_version_migration_and_is_head():
    # Round 5: the head is now the administrator-rule migration b5e7d2c4a961, which directly follows the provenance
    # migration; the provenance migration still follows the credential_version migration.
    # M1 S3/S4: the tenant migrations e1a4c7d2b901..e5e8a1b6f345 follow b5e7d2c4a961; the M1 follow-up revision
    # e6f9b2c7a456 (MS-D131, W L-1/L-3/L-5) follows them; M1 S7 e7a0c3d8b567 (MS-D30, plan 25.4), then M1 S8
    # e8b1d4f0a789 (registry and resource contract, plan 25.2/25.3), then audit Z e9c2f5a1b890 (MS-D146, the start
    # check answers only for the transaction's tenant), then audit AA ea1d4b7c2f01 (MS-D149/D150, the MS-D30 report
    # per tenant, runtime roles cannot claim an attribution), then audit AA eb2e5c8d3a12 (MS-D151..D154, registry
    # check, Unicode blank checks, subjects of the own tenant), which is head.
    script = _script_directory()
    assert script.get_current_head() == "eb2e5c8d3a12"
    assert script.get_revision("eb2e5c8d3a12").down_revision == "ea1d4b7c2f01"
    assert script.get_revision("ea1d4b7c2f01").down_revision == "e9c2f5a1b890"
    assert script.get_revision("e9c2f5a1b890").down_revision == "e8b1d4f0a789"
    assert script.get_revision("e8b1d4f0a789").down_revision == "e7a0c3d8b567"
    assert script.get_revision("e7a0c3d8b567").down_revision == "e6f9b2c7a456"
    assert script.get_revision("e6f9b2c7a456").down_revision == "e5e8a1b6f345"
    assert script.get_revision("e5e8a1b6f345").down_revision == "e4d7f0a5e234"
    assert script.get_revision("e4d7f0a5e234").down_revision == "e3c6e9f4d123"
    assert script.get_revision("e3c6e9f4d123").down_revision == "e2b5d8e3c012"
    assert script.get_revision("e2b5d8e3c012").down_revision == "e1a4c7d2b901"
    assert script.get_revision("e1a4c7d2b901").down_revision == "b5e7d2c4a961"
    assert script.get_revision("b5e7d2c4a961").down_revision == "8c3f5a1e9d27"
    assert script.get_revision("8c3f5a1e9d27").down_revision == "7a4c9e2d1b68"


def test_the_password_policy_version_is_raised_for_round_3():
    assert PASSWORD_POLICY_VERSION >= 3


# --- P8-5: the trigger SQL is the migration's ---------------------------------------------------------------------
def _normalise(sql_text: str) -> str:
    return re.sub(r"\s+", " ", sql_text).strip()


def test_the_startup_trigger_sql_is_the_migration_sql():
    path = next((BACKEND_DIR / "alembic" / "versions").glob("7a4c9e2d1b68_*.py"))
    spec = importlib.util.spec_from_file_location("migration_7a4c9e2d1b68", path)
    module = importlib.util.module_from_spec(spec)
    executed: list[str] = []
    fake_op = SimpleNamespace(add_column=lambda *a, **k: None, execute=lambda sql_text: executed.append(sql_text))
    spec.loader.exec_module(module)
    module.op = fake_op
    module.upgrade()
    assert [_normalise(sql_text) for sql_text in executed] == [
        _normalise(seed.CREDENTIAL_VERSION_FUNCTION_SQL),
        _normalise(seed.CREDENTIAL_VERSION_TRIGGER_SQL),
    ]
    assert module.FUNCTION_NAME == seed.CREDENTIAL_VERSION_FUNCTION
    assert module.TRIGGER_NAME == seed.CREDENTIAL_VERSION_TRIGGER


def test_the_startup_seed_ensures_the_trigger():
    source = Path(seed.__file__).read_text(encoding="utf-8")
    body = source[source.index("def seed_base_data") :]
    assert "_ensure_credential_version_trigger(db)" in body


# --- P8-6: legacy schema markers ----------------------------------------------------------------------------------
def test_legacy_markers_start_at_head_and_follow_the_revision_chain_newest_first():
    script = _script_directory()
    chain = [revision.revision for revision in script.walk_revisions("base", "heads")]  # newest first
    markers = [marker[0] for marker in init_db.LEGACY_SCHEMA_MARKERS]
    assert markers[0] == script.get_current_head()
    positions = [chain.index(revision) for revision in markers]
    assert positions == sorted(positions)
    assert markers[-1] == chain[-1]  # the baseline


def test_every_revision_without_a_marker_is_one_that_can_run_again_on_a_later_schema():
    script = _script_directory()
    chain = [revision.revision for revision in script.walk_revisions("base", "heads")]
    markers = {marker[0] for marker in init_db.LEGACY_SCHEMA_MARKERS}
    # 9c2b4d1a7f88: CREATE SEQUENCE IF NOT EXISTS and a default; 5b7e2c9d4a13: role normalisation and the CHECK
    # constraint, whose presence is the 6f1d3b8a2c57 marker (a schema with the constraint is placed there).
    assert set(chain) - markers == {"9c2b4d1a7f88", "5b7e2c9d4a13"}


class _FakeInspector:
    def __init__(self, tables: dict[str, list[str]]):
        self.tables = tables

    def has_table(self, name):
        return name in self.tables

    def get_columns(self, name):
        return [{"name": column} for column in self.tables[name]]


class _FakeConnection:
    def __init__(self, constraints: set[str]):
        self.constraints = constraints

    def execute(self, _statement, params):
        return SimpleNamespace(first=lambda: (1,) if params["name"] in self.constraints else None)


BASE_TABLES = {"users": ["id", "email", "role"], "ai_account_history": ["id"], "usage_event_request_keys": ["id"]}


@pytest.mark.parametrize(
    "extra_columns, constraints, expected",
    [
        ([], set(), "d8f1a37c4b2e"),
        ([], {"ck_users_role_registered"}, "6f1d3b8a2c57"),
        (["credential_version"], {"ck_users_role_registered"}, "7a4c9e2d1b68"),
        (["credential_version", "credential_env"], {"ck_users_role_registered"}, "8c3f5a1e9d27"),
        (
            ["credential_version", "credential_env", "admin_rule_attestation"],
            {"ck_users_role_registered"},
            "b5e7d2c4a961",
        ),
    ],
)
def test_legacy_schema_is_placed_at_the_newest_revision_it_has(extra_columns, constraints, expected):
    tables = {name: list(columns) for name, columns in BASE_TABLES.items()}
    tables["users"] += extra_columns
    revision = init_db.legacy_schema_revision(_FakeConnection(constraints), _FakeInspector(tables))
    assert revision == expected


def test_an_inconsistent_legacy_schema_is_refused_with_a_message():
    tables = {"users": ["id", "credential_version"]}  # a later column without the earlier tables
    with pytest.raises(init_db.LegacySchemaError) as caught:
        init_db.legacy_schema_revision(_FakeConnection(set()), _FakeInspector(tables))
    assert "inconsistent" in str(caught.value)
    assert "ai_account_history" in str(caught.value)


def test_a_legacy_schema_without_users_is_refused():
    with pytest.raises(init_db.LegacySchemaError):
        init_db.legacy_schema_revision(_FakeConnection(set()), _FakeInspector({"departments": ["id"]}))
