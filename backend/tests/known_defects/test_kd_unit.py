# File Path: backend/tests/known_defects/test_kd_unit.py
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.1
# Known-defect reproductions that need no running services.
# Each test passes while the defect exists. See tests/known_defects/README.md.

import asyncio
from decimal import Decimal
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


def test_kd_ms_d10_assistant_calls_paid_provider_without_budget(monkeypatch):
    """MS-D10: the assistant calls a paid provider with no budget check or reservation."""
    from app.services import assistant

    provider_calls = []
    budget_calls = []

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
    monkeypatch.setattr(budget_service, "evaluate_budget", lambda *a, **k: budget_calls.append("evaluate"))
    monkeypatch.setattr(budget_service, "create_reservation", lambda *a, **k: budget_calls.append("reserve"))
    db = MagicMock()

    answer = asyncio.run(
        assistant.generate_assistant_answer(db, "gateway_chat", ["gateway_chat"], "hello", {})
    )

    assert answer == "paid answer"
    assert len(provider_calls) == 1
    assert budget_calls == []
    added_types = {type(call.args[0]).__name__ for call in db.add.call_args_list}
    assert "BudgetReservation" not in added_types
    assert "CostLedger" not in added_types
