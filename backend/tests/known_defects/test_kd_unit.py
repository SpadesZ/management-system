# File Path: backend/tests/known_defects/test_kd_unit.py
# Timestamp: 2026-12-12T18:00:00+08:00
# Version: v0.4
# Known-defect reproductions that need no running services.
# Each test passes while the defect exists. See tests/known_defects/README.md.

import asyncio
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

from app.services import budget as budget_service
from app.services import gateway_provider
from app.services.pricing import estimate_tokens_from_text


def test_kd_ms_d02_api_key_limit_is_checked_against_department_spend(monkeypatch):
    """MS-D02: the API key hard limit is compared with the whole department's spend."""
    sum_calls: list[dict] = []

    def fake_sum_cost(_db, *, user_id=None, department_id=None, project_id=None):
        sum_calls.append({"user_id": user_id, "department_id": department_id, "project_id": project_id})
        if department_id is not None:
            return Decimal("100")  # other keys in the department already spent 100
        return Decimal("0")

    def fake_entitlement_limit(_db, subject_type, _subject_id):
        if subject_type == "API_KEY":
            return Decimal("5"), Decimal("10")  # this key: soft 5, hard 10, own spend 0
        return None, None

    monkeypatch.setattr(budget_service, "_sum_cost", fake_sum_cost)
    monkeypatch.setattr(budget_service, "_entitlement_limit", fake_entitlement_limit)
    monkeypatch.setattr(budget_service, "_active_project_budget", lambda _db, _pid: None)
    db = MagicMock()
    db.get.return_value = SimpleNamespace(monthly_budget_usd=Decimal("1000"))

    result = budget_service.evaluate_budget(
        db,
        user_id=1,
        department_id=7,
        project_id=None,
        api_key_id=99,
        estimated_cost=Decimal("1"),
    )

    # Correct behaviour: the key has spent 0 of its 10, so the request is allowed.
    assert result.allowed is False
    assert result.rejection_reason == "BUDGET_HARD_LIMIT_EXCEEDED"
    # No spend query is ever scoped to the API key.
    assert all(call["department_id"] == 7 or call["user_id"] == 1 for call in sum_calls)


def test_kd_ms_d01_spend_query_reads_only_settled_ledger():
    """MS-D01 (unit part): current spend comes only from cost_ledger.settled_cost."""
    captured = []
    db = MagicMock()
    db.scalar.side_effect = lambda stmt: captured.append(stmt) or Decimal("0")

    budget_service._sum_cost(db, department_id=1)

    sql = str(captured[0])
    assert "cost_ledger.settled_cost" in sql
    assert "budget_reservations" not in sql


@pytest.mark.parametrize(
    ("text", "minimum_real_tokens"),
    [
        ("你" * 200, 200),  # CJK is about one token per character or more
        ("x" * 4000, 1000),
    ],
)
def test_kd_ms_d03_token_estimate_is_a_character_heuristic(text, minimum_real_tokens):
    """MS-D03: tokens are estimated as len(text) // 4, which under-counts CJK text."""
    input_tokens, output_tokens = estimate_tokens_from_text(text)
    assert input_tokens == len(text) // 4
    assert output_tokens == max(16, input_tokens // 3)
    if "你" in text:
        assert input_tokens < minimum_real_tokens


def _real_provider_client(monkeypatch, handler) -> gateway_provider.ProviderGatewayClient:
    client = gateway_provider.ProviderGatewayClient()
    monkeypatch.setattr(client, "settings", client.settings.model_copy(update={"gateway_mock_provider": False}))
    client.http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client


def test_kd_ms_d04_non_retryable_provider_error_is_retried(monkeypatch):
    """MS-D04: an HTTP 400 marked retryable=False is still sent again."""
    attempts = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        return httpx.Response(400, json={"error": "bad request"})

    client = _real_provider_client(monkeypatch, handler)

    async def run():
        try:
            await client.call_model(provider_base_url="https://provider.invalid/v1", model_code="m", api_key="k", message="hi")
        finally:
            await client.close()

    with pytest.raises(gateway_provider.ProviderCallError) as excinfo:
        asyncio.run(run())

    assert excinfo.value.retryable is False
    assert len(attempts) == 2  # correct behaviour: exactly 1 attempt


def test_kd_ms_d17_cached_and_reasoning_tokens_are_dropped(monkeypatch):
    """MS-D17: provider-reported cached and reasoning tokens are not kept."""

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok"}}],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 40,
                    "total_tokens": 140,
                    "prompt_tokens_details": {"cached_tokens": 60},
                    "completion_tokens_details": {"reasoning_tokens": 25},
                },
            },
        )

    client = _real_provider_client(monkeypatch, handler)

    async def run():
        try:
            return await client.call_model(provider_base_url="https://provider.invalid/v1", model_code="m", api_key="k", message="hi")
        finally:
            await client.close()

    result = asyncio.run(run())
    assert result.input_tokens == 100
    assert not hasattr(result, "cached_input_tokens")
    assert not hasattr(result, "reasoning_tokens")


def test_kd_ms_d18_lava_decrypt_returns_plaintext_when_flagged_encrypted():
    """MS-D18: a value flagged as encrypted but not decryptable is returned as plaintext."""
    from app.api.routers.lava import _decrypt_api_key_value

    assert _decrypt_api_key_value("sk-plain-legacy-key", True) == "sk-plain-legacy-key"


BUDGET_CONTROL_FUNCTIONS = ("evaluate_budget", "create_reservation", "settle_reservation", "release_reservation")


def _spy_on_budget_controls(monkeypatch, calls: list[str]) -> None:
    """Replace every financial-control function wherever code under test could look it up.

    Covers the budget module itself, any already-imported app module that bound the function by name
    (``from app.services.budget import evaluate_budget``), and the assistant module even before it has such
    a name, so a future refactor cannot bypass the spy and make this test pass for the wrong reason.
    """
    from app.services import assistant

    for name in BUDGET_CONTROL_FUNCTIONS:
        original = getattr(budget_service, name)

        def spy(*_args, _name=name, **_kwargs):
            calls.append(_name)
            raise AssertionError(f"{_name} was called")  # stop: a real call would need a real session

        for module_name, module in list(sys.modules.items()):
            if module_name.startswith("app.") and getattr(module, name, None) is original:
                monkeypatch.setattr(module, name, spy)
        monkeypatch.setattr(assistant, name, spy, raising=False)


def test_kd_ms_d10_budget_spy_sees_calls_through_any_import_style(monkeypatch):
    """Guard for the MS-D10 test below: the spy catches module-attribute and from-import lookups."""
    from app.api.routers import gateway
    from app.services import assistant

    calls: list[str] = []
    _spy_on_budget_controls(monkeypatch, calls)
    for lookup in (budget_service.evaluate_budget, gateway.evaluate_budget, assistant.evaluate_budget):
        with pytest.raises(AssertionError):
            lookup()
    assert calls == ["evaluate_budget"] * 3


def test_kd_ms_d10_assistant_calls_paid_provider_without_budget(monkeypatch):
    """MS-D10: the assistant calls a paid provider with no budget check or reservation."""
    from app.services import assistant

    provider_calls = []
    budget_calls: list[str] = []

    async def fake_completion(**kwargs):
        provider_calls.append(kwargs)
        return "paid answer"

    monkeypatch.setattr(
        assistant,
        "_resolve_bound_connection",
        lambda _db, task_id: assistant.BoundConnection(
            task_id=task_id, connection_id=1, vendor="openai", model_name="gpt-x", api_key="sk-test"
        ),
    )
    monkeypatch.setattr(assistant, "get_settings", lambda: SimpleNamespace(gateway_mock_provider=False))
    monkeypatch.setattr(assistant, "_call_openai_style_completion", fake_completion)
    _spy_on_budget_controls(monkeypatch, budget_calls)
    db = MagicMock()

    answer = asyncio.run(
        assistant.generate_assistant_answer(db, "gateway_chat", ["gateway_chat"], "hello", {})
    )

    # Correct behaviour: evaluate_budget and create_reservation run before the paid call.
    assert answer == "paid answer"
    assert len(provider_calls) == 1
    assert budget_calls == []
    added_types = {type(call.args[0]).__name__ for call in db.add.call_args_list}
    assert "BudgetReservation" not in added_types
    assert "CostLedger" not in added_types


def test_kd_ms_d30_usage_event_without_user_is_attributed_to_the_recorder(monkeypatch):
    """MS-D30: usage recorded without a user is attributed to whoever recorded it (fabricated attribution)."""
    from app.api.routers import resource_usage_events as router_module
    from app.schemas.resource_usage_event import ResourceUsageEventCreate

    monkeypatch.setattr(router_module, "get_scope_context", lambda _actor: None)
    monkeypatch.setattr(router_module, "allowed_department_ids", lambda _db, _context: None)
    monkeypatch.setattr(router_module, "ensure_resource_scope", lambda _department_id, _allowed: True)
    monkeypatch.setattr(router_module, "recompute_limit_state", lambda *_a, **_k: None)
    monkeypatch.setattr(router_module, "write_audit_log", lambda *_a, **_k: None)
    monkeypatch.setattr(router_module, "ResourceUsageEventRead", SimpleNamespace(model_validate=lambda event: event))

    db = MagicMock()
    db.get.return_value = SimpleNamespace(department_id=3)  # the API key the usage belongs to
    recorder = SimpleNamespace(id=42, role="ADMIN")
    # An aggregate import: the provider reports usage for a shared key, with no individual user.
    payload = ResourceUsageEventCreate(api_key_id=5, event_source="PROVIDER_IMPORT", input_tokens=1000, output_tokens=200)
    assert payload.actor_user_id is None

    event = router_module.create_resource_usage_event(payload, db, recorder)

    # Correct behaviour: actor_user_id stays NULL (attribution unknown) instead of the recorder's id.
    assert event.actor_user_id == recorder.id
    assert db.add.call_args.args[0] is event


def test_kd_ms_d31_account_login_secrets_can_be_stored_and_the_account_granted_to_many_users():
    """MS-D31: an AI account can hold a login password or session cookie and be granted to several users."""
    from app.api.routers import ai_accounts as router_module
    from app.models.entities import AIAccountAccessGrant, AIAccountCredential
    from app.schemas.ai_account import AIAccountCredentialCreate

    for kind in ("PASSWORD", "COOKIE"):
        stored = AIAccountCredentialCreate.model_validate(
            {"credential_name": "seat login", "credential_type": kind, "plain_secret": "xxxx"}
        )
        assert stored.credential_type == kind
    type_check = next(
        str(constraint.sqltext)
        for constraint in AIAccountCredential.__table__.constraints
        if constraint.name == "ck_ai_account_credential_type"
    )
    assert "'PASSWORD'" in type_check and "'COOKIE'" in type_check

    # A stateful fake session: scalar() answers the grant query from the grants added so far, by evaluating
    # its WHERE clause. A "single custodian" or "one grant per account" fix changes what the query asks
    # (or adds a check) and makes this test fail, as it should (repair cycle 2, audit D L-3).
    db = _GrantStore()
    grants = [
        router_module._create_access_grant(db, account_id=1, user_id=user_id, granted_by_user_id=99, grant_reason=None)
        for user_id in (10, 11, 12)
    ]

    # Correct behaviour (pending Owner decision): no shared login secrets, or a single custodian per account.
    assert [grant.user_id for grant in grants] == [10, 11, 12]
    assert all(isinstance(grant, AIAccountAccessGrant) and grant.ai_account_id == 1 for grant in grants)
    active = [row for row in db.rows if isinstance(row, AIAccountAccessGrant) and row.status == "ACTIVE"]
    assert sorted(row.user_id for row in active) == [10, 11, 12]  # three ACTIVE grants on one account at once
    assert db.grant_queries == 3  # the store really answered each "already granted?" query

    # The only thing the store refuses is the same user twice, which shows it answers queries from its rows.
    with pytest.raises(Exception) as excinfo:
        router_module._create_access_grant(db, account_id=1, user_id=11, granted_by_user_id=99, grant_reason=None)
    assert getattr(excinfo.value, "status_code", None) == 409


class _GrantStore:
    """Minimal session for _create_access_grant: keeps added rows and answers equality-only SELECTs on them."""

    def __init__(self) -> None:
        self.rows: list = []
        self.grant_queries = 0

    def add(self, row) -> None:
        self.rows.append(row)

    def flush(self) -> None:
        for index, row in enumerate(self.rows, start=1):
            if getattr(row, "id", None) is None:
                row.id = index

    def scalar(self, statement):
        from sqlalchemy.sql import operators
        from sqlalchemy.sql.elements import BinaryExpression, BindParameter, BooleanClauseList

        entity = statement.column_descriptions[0]["entity"]
        assert entity is not None, f"unexpected query shape: {statement}"
        criteria = []

        def collect(clause) -> None:
            if isinstance(clause, BooleanClauseList) and clause.operator is operators.and_:
                for item in clause.clauses:
                    collect(item)
            elif isinstance(clause, BinaryExpression) and clause.operator is operators.eq and isinstance(
                clause.right, BindParameter
            ):
                criteria.append((clause.left.key, clause.right.effective_value))
            else:
                raise AssertionError(f"unexpected query shape, update the MS-D31 test: {statement}")

        for clause in statement._where_criteria:
            collect(clause)
        if entity.__name__ == "AIAccountAccessGrant":
            self.grant_queries += 1
        for row in self.rows:
            if isinstance(row, entity) and all(getattr(row, key) == value for key, value in criteria):
                return row
        return None


def test_kd_ms_d32_cost_aggregates_ignore_currency(monkeypatch):
    """MS-D32: spend totals add settled_cost across currencies and label the sum as USD; no FX table exists."""
    from app.api.routers import costs as costs_router
    from app.db.base import Base
    from app.models import entities  # noqa: F401  (registers every table on Base.metadata)
    from app.schemas.common import PaginationQuery

    captured = []
    db = MagicMock()
    db.scalar.side_effect = lambda stmt: captured.append(stmt) or Decimal("0")
    budget_service._sum_cost(db, department_id=1)

    monkeypatch.setattr(costs_router, "get_scope_context", lambda _user: None)
    monkeypatch.setattr(costs_router, "allowed_department_ids", lambda _db, _context: None)
    db.execute.side_effect = lambda stmt: captured.append(stmt) or MagicMock(one=lambda: (2, 30, Decimal("7")))
    summary = costs_router.cost_summary(db, SimpleNamespace(id=1), PaginationQuery())

    for stmt in captured:
        sql = str(stmt)
        assert "settled_cost" in sql
        # Correct behaviour: totals are grouped by currency or converted with a dated FX rate.
        assert "currency" not in sql
    assert summary["total_cost_usd"] == Decimal("7")
    assert "cost_ledger" in Base.metadata.tables
    assert not [name for name in Base.metadata.tables if "fx" in name or "exchange" in name or "rate" in name]


def test_kd_ms_d36_production_settings_accept_a_redis_url_without_password(monkeypatch, tmp_path):
    """MS-D36: production validation never looks at REDIS_URL; compose runs Redis without a password."""
    import secrets as _secrets

    from cryptography.fernet import Fernet

    from app.core.config import Settings, find_insecure_settings

    monkeypatch.chdir(tmp_path)
    for name in ("POSTGRES_PASSWORD", "REDIS_URL", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(
        app_env="production",
        debug=False,
        jwt_secret_key=_secrets.token_urlsafe(48),
        master_encryption_key=Fernet.generate_key().decode("ascii"),
        default_admin_password="Tr4il-Mix-Orbit-91",
        database_url="postgresql+psycopg2://llm_finops:Tr4il-Mix-Orbit-91@db:5432/llm_finops",
        cors_allowed_origins="https://finops.example.com",
        redis_url="redis://redis:6379/0",
    )
    # Correct behaviour: production refuses a REDIS_URL without credentials (or without TLS off-host).
    assert find_insecure_settings(settings) == []
    compose = (Path(__file__).resolve().parents[3] / "docker-compose.yml").read_text(encoding="utf-8")
    redis_service = compose.split("\n  redis:\n", 1)[1].split("\n  backend:\n", 1)[0]
    assert "requirepass" not in redis_service


def test_kd_ms_d37_missing_app_env_means_development_and_skips_every_check(monkeypatch, tmp_path):
    """MS-D37: without APP_ENV the settings are development (fail open): example secrets only log warnings."""
    from app.core.config import Settings, validate_runtime_settings

    monkeypatch.chdir(tmp_path)  # no .env
    for name in ("APP_ENV", "DEBUG", "JWT_SECRET_KEY", "MASTER_ENCRYPTION_KEY", "DEFAULT_ADMIN_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings()
    # Correct behaviour: APP_ENV is required (or unset means production) outside the container image.
    assert validate_runtime_settings(settings) is settings
    assert settings.app_env == "development"
    assert settings.is_production_like is False


def test_kd_ms_d47_common_word_with_an_extra_letter_or_rare_word_is_accepted():
    """MS-D47: the password rules are a short word list plus patterns, not a blocklist of leaked passwords.
    A very common word followed by digits, symbols and one more letter, or a common word not on the list, is
    still accepted for the admin and database passwords (audit H N-3, repair cycle 4; M1 adds a blocklist)."""
    from app.core.config import admin_password_issue, database_password_issue

    for password in ("Welcome@2026x", "Changeme2026!x", "Football!2026a"):
        # Correct behaviour: refused as a well-known password.
        assert admin_password_issue(password) is None, password
        assert database_password_issue(password) is None, password
    assert admin_password_issue("Batman-2026!") is None  # "batman" is frequent but not on the short list
