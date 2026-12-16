"""The approved Stage 3 model catalog (Block 3.2; ADR-0009, Project Status 3.1).

Four models: a low-cost and a balanced model per provider. Facts and prices
come from the official provider pages read on 2026-12-15 (sources on each
entry). An entry has ``execution_enabled=False`` until its controlled
inference verification is accepted (Block 3.6): ``gpt-6-luna``, ``gpt-6.2-sol``
and ``claude-haiku-5-5`` were verified on 2026-12-16 and accepted by the
developer; ``claude-sonnet-5-5`` stays a disabled candidate (its runtime
thinking verification is unresolved; revisited only for Model Routing or
Evaluations). Every entry keeps ``private_data_approved=False`` until the
developer approves each provider's data handling, so private principals are
refused by every model; enablement alone admits demo principals only to the
demo-allowed models (Luna, Haiku). Adding or changing a model or a price is a
reviewed code change with a new verification date.

Values derived rather than read from a table are marked in comments.
"""

from datetime import date
from decimal import Decimal
from typing import Final

from app.infrastructure.llm.registry import (
    Capabilities,
    CapabilityStatus,
    DataHandling,
    LongContextTier,
    ModelEntry,
    ModelPolicy,
    ModelRegistry,
    ModelSpec,
    PriceSet,
    PriceTier,
    Provider,
    ReasoningControl,
    ReasoningSetting,
    ReasoningSpec,
    ThinkingMode,
    model_key,
)

REGISTRY_VERSION: Final = "2026-12-16.1"  # Block 3.6: verified models enabled
VERIFIED_ON: Final = date(2026, 12, 15)
# Controlled inference verification accepted (Block 3.6; evidence
# .local/inference-verification/20261216T095131Z.json, summarized in Project Status).
INFERENCE_VERIFIED_ON: Final = date(2026, 12, 16)

_SUPPORTED = CapabilityStatus.SUPPORTED
_UNSUPPORTED = CapabilityStatus.UNSUPPORTED

_OPENAI_DOCS = "https://developers.openai.com/api/docs"
_ANTHROPIC_DOCS = "https://platform.claude.com/docs/en"
_OPENAI_PRICING = (f"{_OPENAI_DOCS}/pricing",)
_ANTHROPIC_PRICING = (f"{_ANTHROPIC_DOCS}/about-claude/pricing",)

# Both providers: standard retention of up to 30 days, no ZDR, no training on
# API data; developer-confirmed account settings (Block 3.1). OpenAI data
# residency and Anthropic inference geography are both global.
_OPENAI_DATA_HANDLING: Final = DataHandling(
    retention_up_to_days=30,
    zero_data_retention=False,
    trains_on_api_data=False,
    inference_geography="global",
    verified_on=VERIFIED_ON,
)
_ANTHROPIC_DATA_HANDLING: Final = DataHandling(
    retention_up_to_days=30,
    zero_data_retention=False,
    trains_on_api_data=False,
    inference_geography="global",
    verified_on=VERIFIED_ON,
)

# Streaming, structured outputs and function calling are listed under
# "Supported features" on both OpenAI model pages; Anthropic documents
# streaming, structured outputs and tool use for the Messages API.
_ALL_SUPPORTED: Final = Capabilities(
    streaming=_SUPPORTED, structured_output=_SUPPORTED, tool_calling=_SUPPORTED
)

# OpenAI: 1,050,000-token context, 922,000 input, 128,000 output (model pages).
_OPENAI_CONTEXT = 1_050_000
_OPENAI_MAX_INPUT = 922_000
_OPENAI_MAX_OUTPUT = 128_000
# OpenAI long context: "more than 272K input tokens ... 2x input and cache
# rates and 1.5x output for the full request".
_OPENAI_LONG_CONTEXT_THRESHOLD = 272_000

# Anthropic: 1M-token context and 128K synchronous output (models overview). No
# separate input limit is documented, so the input limit is the context window.
_ANTHROPIC_CONTEXT = 1_000_000
_ANTHROPIC_MAX_OUTPUT = 128_000
_ANTHROPIC_EFFORTS = ("low", "medium", "high", "xhigh", "max")


def _price_set(
    key: str,
    sources: tuple[str, ...],
    standard: PriceTier,
    long_context: LongContextTier | None,
) -> PriceSet:
    return PriceSet(
        pricing_version=f"{key}@{VERIFIED_ON.isoformat()}",
        effective_from=VERIFIED_ON,
        verified_on=VERIFIED_ON,
        sources=sources,
        standard=standard,
        long_context=long_context,
    )


def _tier(
    input_: str, cached: str, write: str, write_extended: str, output: str
) -> PriceTier:
    return PriceTier(
        input=Decimal(input_),
        cached_input=Decimal(cached),
        cache_write=Decimal(write),
        cache_write_extended=Decimal(write_extended),
        output=Decimal(output),
    )


_LUNA = model_key(Provider.OPENAI, "gpt-6-luna")
_SOL = model_key(Provider.OPENAI, "gpt-6.2-sol")
_HAIKU = model_key(Provider.ANTHROPIC, "claude-haiku-5-5")
_SONNET = model_key(Provider.ANTHROPIC, "claude-sonnet-5-5")

GPT_6_LUNA: Final = ModelEntry(
    key=_LUNA,
    spec=ModelSpec(
        provider=Provider.OPENAI,
        provider_model_id="gpt-6-luna",
        context_window_tokens=_OPENAI_CONTEXT,
        max_input_tokens=_OPENAI_MAX_INPUT,
        max_output_tokens=_OPENAI_MAX_OUTPUT,
        capabilities=_ALL_SUPPORTED,
        reasoning=ReasoningSpec(
            control=ReasoningControl.OPENAI_REASONING_EFFORT,
            supported_efforts=("none", "low", "medium", "high", "xhigh", "max"),
            default_effort="medium",
            can_disable=_SUPPORTED,
        ),
        verified_on=VERIFIED_ON,
        sources=(f"{_OPENAI_DOCS}/models/gpt-6-luna",),
    ),
    price_sets=(
        _price_set(
            _LUNA,
            _OPENAI_PRICING,
            # 30-minute cache write 0.125; 12-hour cache write 0.25.
            standard=_tier("0.10", "0.01", "0.125", "0.25", "0.50"),
            long_context=LongContextTier(
                threshold_tokens=_OPENAI_LONG_CONTEXT_THRESHOLD,
                # Input, cached input and output from the pricing table; cache
                # writes derived from the documented 2x rule.
                rates=_tier("0.20", "0.02", "0.25", "0.50", "0.75"),
            ),
        ),
    ),
    data_handling=_OPENAI_DATA_HANDLING,
    policy=ModelPolicy(
        execution_enabled=True,
        inference_verified_on=INFERENCE_VERIFIED_ON,
        private_data_approved=False,
        private_max_output_tokens=2_048,
        demo_max_output_tokens=512,
        reasoning=ReasoningSetting(effort="none"),
    ),
)

GPT_6_2_SOL: Final = ModelEntry(
    key=_SOL,
    spec=ModelSpec(
        provider=Provider.OPENAI,
        provider_model_id="gpt-6.2-sol",
        context_window_tokens=_OPENAI_CONTEXT,
        max_input_tokens=_OPENAI_MAX_INPUT,
        max_output_tokens=_OPENAI_MAX_OUTPUT,
        capabilities=_ALL_SUPPORTED,
        reasoning=ReasoningSpec(
            control=ReasoningControl.OPENAI_REASONING_EFFORT,
            # From the models catalog; the model page lists none. "The API
            # rejects requests that set reasoning effort to `none`." The
            # default effort is not documented.
            supported_efforts=("low", "medium", "high", "xhigh", "max"),
            default_effort=None,
            can_disable=_UNSUPPORTED,
        ),
        verified_on=VERIFIED_ON,
        sources=(
            f"{_OPENAI_DOCS}/models/gpt-6.2-sol",
            f"{_OPENAI_DOCS}/models",
            f"{_OPENAI_DOCS}/guides/reasoning",
        ),
    ),
    price_sets=(
        _price_set(
            _SOL,
            _OPENAI_PRICING,
            # 30-minute cache write 2.50; 12-hour cache write 5.00.
            standard=_tier("2.00", "0.10", "2.50", "5.00", "10.00"),
            long_context=LongContextTier(
                threshold_tokens=_OPENAI_LONG_CONTEXT_THRESHOLD,
                # Cache writes derived from the documented 2x rule.
                rates=_tier("4.00", "0.20", "5.00", "10.00", "15.00"),
            ),
        ),
    ),
    data_handling=_OPENAI_DATA_HANDLING,
    policy=ModelPolicy(
        execution_enabled=True,
        inference_verified_on=INFERENCE_VERIFIED_ON,
        private_data_approved=False,
        private_max_output_tokens=2_048,
        demo_max_output_tokens=None,
        reasoning=ReasoningSetting(effort="low"),
    ),
)

CLAUDE_HAIKU_5_5: Final = ModelEntry(
    key=_HAIKU,
    spec=ModelSpec(
        provider=Provider.ANTHROPIC,
        provider_model_id="claude-haiku-5-5",
        context_window_tokens=_ANTHROPIC_CONTEXT,
        max_input_tokens=_ANTHROPIC_CONTEXT,
        max_output_tokens=_ANTHROPIC_MAX_OUTPUT,
        capabilities=_ALL_SUPPORTED,
        reasoning=ReasoningSpec(
            control=ReasoningControl.ANTHROPIC_THINKING,
            supported_efforts=_ANTHROPIC_EFFORTS,
            default_effort="medium",
            # Effort page: "You can also send `thinking: {"type": "disabled"}`
            # at `high` effort or below. At `xhigh` or `max`, it returns a 400
            # error". Thinking is on by default.
            can_disable=_SUPPORTED,
            disable_rejected_at_efforts=("xhigh", "max"),
        ),
        verified_on=VERIFIED_ON,
        sources=(
            f"{_ANTHROPIC_DOCS}/about-claude/models/overview",
            f"{_ANTHROPIC_DOCS}/build-with-claude/effort",
        ),
    ),
    price_sets=(
        _price_set(
            _HAIKU,
            _ANTHROPIC_PRICING,
            # Prompts up to 100,000 tokens: 5-minute write 0.125, 1-hour 0.20.
            standard=_tier("0.10", "0.01", "0.125", "0.20", "0.50"),
            long_context=LongContextTier(
                threshold_tokens=100_000,
                rates=_tier("0.50", "0.05", "0.625", "1", "2.50"),
            ),
        ),
    ),
    data_handling=_ANTHROPIC_DATA_HANDLING,
    policy=ModelPolicy(
        execution_enabled=True,
        inference_verified_on=INFERENCE_VERIFIED_ON,
        private_data_approved=False,
        private_max_output_tokens=2_048,
        demo_max_output_tokens=512,
        # Low-cost role: no thinking; effort left at the provider default.
        reasoning=ReasoningSetting(effort=None, thinking=ThinkingMode.DISABLED),
    ),
)

CLAUDE_SONNET_5_5: Final = ModelEntry(
    key=_SONNET,
    spec=ModelSpec(
        provider=Provider.ANTHROPIC,
        provider_model_id="claude-sonnet-5-5",
        context_window_tokens=_ANTHROPIC_CONTEXT,
        max_input_tokens=_ANTHROPIC_CONTEXT,
        max_output_tokens=_ANTHROPIC_MAX_OUTPUT,
        capabilities=_ALL_SUPPORTED,
        reasoning=ReasoningSpec(
            control=ReasoningControl.ANTHROPIC_THINKING,
            supported_efforts=_ANTHROPIC_EFFORTS,
            default_effort="high",
            # The Models API reports `thinking.types.disabled.supported` as false.
            can_disable=_UNSUPPORTED,
        ),
        verified_on=VERIFIED_ON,
        sources=(
            f"{_ANTHROPIC_DOCS}/about-claude/models/overview",
            f"{_ANTHROPIC_DOCS}/build-with-claude/effort",
        ),
    ),
    price_sets=(
        _price_set(
            _SONNET,
            _ANTHROPIC_PRICING,
            # 5-minute write 2.50, 1-hour 4; no prompt-length tier.
            standard=_tier("2", "0.10", "2.50", "4", "10"),
            long_context=None,
        ),
    ),
    data_handling=_ANTHROPIC_DATA_HANDLING,
    policy=ModelPolicy(
        # Disabled candidate (Block 3.6 closure): adaptive thinking was not
        # observed in the controlled verification; revisit only when Model
        # Routing or Evaluations require it.
        execution_enabled=False,
        private_data_approved=False,
        # Larger cap because thinking cannot be disabled and counts toward it.
        private_max_output_tokens=4_096,
        demo_max_output_tokens=None,
        # Adaptive thinking at the provider default effort; the effort used in
        # chat is decided with the Anthropic adapter (Block 3.4).
        reasoning=ReasoningSetting(effort=None, thinking=ThinkingMode.ADAPTIVE),
    ),
)

MODEL_REGISTRY: Final = ModelRegistry(
    REGISTRY_VERSION, (GPT_6_LUNA, GPT_6_2_SOL, CLAUDE_HAIKU_5_5, CLAUDE_SONNET_5_5)
)
