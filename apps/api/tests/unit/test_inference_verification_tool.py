"""The controlled inference verification harness, without network (Block 3.6).

Only the plan, the dry run and the guards run here; ``--execute`` is never
called, so nothing is sent.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.config import Settings
from app.infrastructure.llm import MODEL_REGISTRY, Provider
from tools.inference_verification import (
    CACHE_PROBE_MIN_TOKENS,
    HARD_CEILING_USD,
    MAX_PROVIDER_REQUESTS,
    MODELS,
    GuardError,
    check_guards,
    expects_reasoning,
    main,
    plan,
    planned_requests,
    thinking_probe,
    verification_policy,
    verification_registry,
)

DAY = date(2026, 12, 16)


def test_plan_is_bounded_and_fits_the_proposed_limit() -> None:
    rows = plan(MODELS, Settings(), DAY)
    assert len(rows) == 16 <= MAX_PROVIDER_REQUESTS
    per_model = {
        key: [r.request_id for r in rows if r.model_key == key] for key in MODELS
    }
    assert per_model == {
        "openai:gpt-6-luna": ["R1", "R2", "R3", "R4a", "R4b"],
        "openai:gpt-6.2-sol": ["R1", "R2", "R3", "R4a", "R4b"],
        "anthropic:claude-haiku-5-5": ["R1", "R2", "R3"],
        "anthropic:claude-sonnet-5-5": ["R1", "R2", "R3"],
    }
    total = sum(row.worst_case_micro_usd for row in rows)
    assert total <= 400_000 <= HARD_CEILING_USD * 1_000_000
    caps = {row.model_key: row.max_output_tokens for row in rows}
    # Each model at its private (production) output cap.
    assert caps == {
        key: MODEL_REGISTRY.get(key).policy.private_max_output_tokens for key in MODELS
    }


def test_cache_probe_is_large_enough_for_openai_caching() -> None:
    (probe,) = {
        p.request.serialized_size_bytes()
        for p in planned_requests(Provider.OPENAI)
        if p.cache_probe
    }
    # At about 4-5 bytes per token, the probe is well above twice the
    # 1,024-token minimum; the run also checks the reported input count.
    assert probe >= 5 * CACHE_PROBE_MIN_TOKENS
    assert probe <= Settings().llm_private_max_input_bytes
    assert not any(p.cache_probe for p in planned_requests(Provider.ANTHROPIC))


def test_reasoning_expectations_follow_the_registry() -> None:
    assert {key: expects_reasoning(key) for key in MODELS} == {
        "openai:gpt-6-luna": False,  # effort none
        "openai:gpt-6.2-sol": True,  # effort low
        "anthropic:claude-haiku-5-5": False,  # thinking disabled
        "anthropic:claude-sonnet-5-5": True,  # adaptive thinking
    }


def test_dry_run_sends_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    output = capsys.readouterr().out
    assert "dry run: nothing was sent" in output
    assert "provider_requests<=16 (max 20, retries off)" in output


@pytest.mark.parametrize(
    ("approved", "message"),
    [
        (None, "required"),
        (Decimal("0"), "approved limit"),
        (Decimal("0.51"), "approved limit"),
        (Decimal("0.000001"), "exceeds"),
    ],
)
def test_execute_guards_refuse_before_any_request(
    approved: Decimal | None, message: str
) -> None:
    with pytest.raises(GuardError, match=message):
        check_guards(approved, 1_000)
    assert check_guards(Decimal("0.40"), 1_000) == 400_000


def test_execute_refuses_without_approval_and_sends_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--execute"]) == 2
    assert "refused" in capsys.readouterr().err


def test_verification_copies_never_approve_private_data() -> None:
    registry = verification_registry(MODELS)
    for key in MODELS:
        entry = registry.get(key)
        assert entry.policy.execution_enabled
        assert not entry.policy.private_data_approved
        assert entry.policy.demo_max_output_tokens == (
            entry.policy.private_max_output_tokens
        )
    partial = verification_registry(["openai:gpt-6-luna"])
    sol = partial.get("openai:gpt-6.2-sol")
    sonnet = partial.get("anthropic:claude-sonnet-5-5")
    assert not sonnet.policy.execution_enabled  # unselected and not verified
    assert sol.policy.demo_max_output_tokens is None  # unselected: unchanged
    # The harness never changes the shipped catalog or approves private data.
    assert not any(e.policy.private_data_approved for e in MODEL_REGISTRY.entries())
    assert (
        MODEL_REGISTRY.get("openai:gpt-6.2-sol").policy.demo_max_output_tokens is None
    )
    policy = verification_policy(Settings(), 400_000)
    assert policy.demo == policy.private
    assert {
        policy.budgets.project_global,
        policy.budgets.private_user,
        policy.budgets.demo_global,
        policy.budgets.demo_session,
    } == {400_000}


def test_sonnet_thinking_probe_is_one_bounded_request(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rows = plan(["anthropic:claude-sonnet-5-5"], Settings(), DAY, probe=True)
    assert [(r.model_key, r.request_id, r.max_output_tokens) for r in rows] == [
        ("anthropic:claude-sonnet-5-5", "R5", 4_096)
    ]
    assert rows[0].worst_case_micro_usd <= 50_000
    (probe,) = thinking_probe()
    assert probe.reasoning_probe
    assert "Think carefully before responding" in probe.request.instructions
    assert main(["--sonnet-thinking-probe"]) == 0
    output = capsys.readouterr().out
    assert "provider_requests<=1" in output
    assert "dry run: nothing was sent" in output


def test_approved_limit_is_additional_to_the_days_prior_usage() -> None:
    policy = verification_policy(
        Settings(),
        50_000,
        prior_project_micro_usd=12_287,
        prior_demo_micro_usd=12_287,
    )
    assert policy.budgets.project_global == 62_287
    assert policy.budgets.demo_global == 62_287
    # The new session's own window and the per-user scope start empty.
    assert policy.budgets.demo_session == 50_000
    assert policy.budgets.private_user == 50_000
