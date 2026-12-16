"""LLM execution settings, policy mapping and ledger value rules (Block 3.6).

No database and no provider: settings validation, the mapping of settings to
the execution policy, and the validation of budget and session-lifetime limits.
"""

from datetime import timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.modules.conversations import ExecutionPolicy
from app.modules.identity import (
    BudgetLimits,
    DemoQuotaPolicy,
    QuotaLimit,
    SessionLifetimeLimit,
)


def _error_types(error: ValidationError) -> set[str]:
    return {detail["type"] for detail in error.errors()}


@pytest.mark.parametrize(
    ("name", "value", "error_type"),
    [
        ("AIEL_LLM_PRIVATE_MAX_OUTPUT_TOKENS", "0", "llm_output_cap_range"),
        ("AIEL_LLM_DEMO_MAX_OUTPUT_TOKENS", "32769", "llm_output_cap_range"),
        ("AIEL_LLM_PRIVATE_MAX_INPUT_BYTES", "1048577", "llm_input_cap_range"),
        ("AIEL_LLM_DEMO_MAX_INPUT_BYTES", "0", "llm_input_cap_range"),
        ("AIEL_LLM_CONNECT_TIMEOUT_SECONDS", "0", "llm_timeout_range"),
        ("AIEL_LLM_IDLE_TIMEOUT_SECONDS", "601", "llm_timeout_range"),
        ("AIEL_LLM_PRIVATE_RUN_DEADLINE_SECONDS", "-1", "llm_timeout_range"),
        ("AIEL_LLM_BUDGET_PROJECT_GLOBAL_MICRO_USD", "0", "llm_budget_range"),
        ("AIEL_LLM_BUDGET_DEMO_SESSION_MICRO_USD", "1000000001", "llm_budget_range"),
        ("AIEL_LLM_PRIVATE_RUNS_PER_HOUR", "0", "llm_run_quota_range"),
        ("AIEL_LLM_DEMO_RUNS_PER_SESSION", "100001", "llm_run_quota_range"),
        ("AIEL_LLM_DEMO_RUNS_PER_DAY", "ten", "int_parsing"),
    ],
)
def test_out_of_range_values_are_rejected_without_disclosure(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, error_type: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError) as caught:
        Settings()
    assert _error_types(caught.value) == {error_type}
    assert {detail["input"] for detail in caught.value.errors()} == {"[hidden]"}


@pytest.mark.parametrize(
    "overrides",
    [
        {"llm_private_first_delta_seconds": 121},
        {"llm_demo_first_delta_seconds": 61},
        {"llm_idle_timeout_seconds": 61},
        {"llm_connect_timeout_seconds": 30},
        {"llm_private_run_deadline_seconds": 5},
    ],
)
def test_timeouts_must_fit_inside_the_run_deadline(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as caught:
        Settings(**overrides)
    assert _error_types(caught.value) == {"llm_timeout_order"}
    assert {detail["input"] for detail in caught.value.errors()} == {"[hidden]"}


def test_policy_maps_every_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(
        llm_private_max_output_tokens=2_000,
        llm_demo_max_output_tokens=300,
        llm_private_max_input_bytes=40_000,
        llm_demo_max_input_bytes=4_000,
        llm_idle_timeout_seconds=20,
        llm_private_first_delta_seconds=50,
        llm_demo_first_delta_seconds=25,
        llm_private_run_deadline_seconds=100,
        llm_demo_run_deadline_seconds=50,
        llm_budget_project_global_micro_usd=7,
        llm_budget_private_user_micro_usd=6,
        llm_budget_demo_global_micro_usd=5,
        llm_budget_demo_session_micro_usd=4,
        llm_private_runs_per_hour=3,
        llm_private_runs_per_day=9,
        llm_demo_runs_per_10_minutes=2,
        llm_demo_runs_per_session=8,
        llm_demo_runs_per_day=11,
    )
    policy = ExecutionPolicy.from_settings(settings)
    assert (policy.private.max_output_tokens, policy.demo.max_output_tokens) == (
        2_000,
        300,
    )
    assert (policy.private.max_input_bytes, policy.demo.max_input_bytes) == (
        40_000,
        4_000,
    )
    assert (policy.private.first_delta_seconds, policy.demo.first_delta_seconds) == (
        50,
        25,
    )
    assert (
        policy.private.run_deadline_seconds,
        policy.demo.run_deadline_seconds,
        policy.idle_seconds,
    ) == (100, 50, 20)
    assert policy.budgets == BudgetLimits(
        project_global=7, private_user=6, demo_global=5, demo_session=4
    )
    assert [(q.limit, q.window) for q in policy.private_quota.per_user] == [
        (3, timedelta(hours=1)),
        (9, timedelta(days=1)),
    ]
    assert [(q.limit, q.window) for q in policy.demo_quota.per_session] == [
        (2, timedelta(minutes=10))
    ]
    assert [(q.limit, q.window) for q in policy.demo_quota.demo_wide] == [
        (11, timedelta(days=1))
    ]
    assert policy.demo_quota.per_session_lifetime == (
        SessionLifetimeLimit("chat_run", 8),
    )


@pytest.mark.parametrize(
    "values",
    [
        {"project_global": 0},
        {"private_user": 1_000_000_001},
        {"demo_global": -1},
    ],
)
def test_budget_limits_are_bounded(values: dict[str, int]) -> None:
    fields = {
        "project_global": 1,
        "private_user": 1,
        "demo_global": 1,
        "demo_session": 1,
        **values,
    }
    with pytest.raises(ValueError, match="budget limits"):
        BudgetLimits(**fields)


def test_budget_limits_reject_non_integers() -> None:
    with pytest.raises(TypeError):
        BudgetLimits(project_global=True, private_user=1, demo_global=1, demo_session=1)


def test_session_lifetime_limits_cannot_share_an_epoch_counter() -> None:
    lifetime = SessionLifetimeLimit("chat_run", 10)
    with pytest.raises(ValueError, match="lifetime counter"):
        DemoQuotaPolicy(
            per_session=(QuotaLimit("chat_run", 5, timedelta(hours=2)),),
            demo_wide=(QuotaLimit("chat_run", 100, timedelta(days=1)),),
            per_session_lifetime=(lifetime,),
        )
    with pytest.raises(ValueError, match="two limits"):
        DemoQuotaPolicy(
            per_session=(QuotaLimit("chat_run", 5, timedelta(minutes=10)),),
            demo_wide=(QuotaLimit("chat_run", 100, timedelta(days=1)),),
            per_session_lifetime=(lifetime, SessionLifetimeLimit("chat_run", 3)),
        )
    with pytest.raises(ValueError, match="lowercase identifier"):
        SessionLifetimeLimit("Chat Run", 1)
