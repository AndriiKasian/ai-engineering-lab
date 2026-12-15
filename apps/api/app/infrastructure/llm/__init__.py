"""Shared LLM infrastructure (Architecture §9.5; ADR-0006, ADR-0009).

From Block 3.2: the typed, static Model Registry. It describes models and their
dated prices; it makes no provider call and no routing, admission or budget
decision. The LLM Gateway, provider adapters and the Model Router are added in
later Stage 3 blocks. This package imports nothing from ``app.modules``.
"""

from app.infrastructure.llm.catalog import MODEL_REGISTRY, REGISTRY_VERSION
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
    PrincipalKind,
    Provider,
    ReasoningControl,
    ReasoningSetting,
    ReasoningSpec,
    RegistryValidationError,
    ThinkingMode,
    UnknownModelError,
    cost_micro_usd,
    model_key,
)

__all__ = [
    "MODEL_REGISTRY",
    "REGISTRY_VERSION",
    "Capabilities",
    "CapabilityStatus",
    "DataHandling",
    "LongContextTier",
    "ModelEntry",
    "ModelPolicy",
    "ModelRegistry",
    "ModelSpec",
    "PriceSet",
    "PriceTier",
    "PrincipalKind",
    "Provider",
    "ReasoningControl",
    "ReasoningSetting",
    "ReasoningSpec",
    "RegistryValidationError",
    "ThinkingMode",
    "UnknownModelError",
    "cost_micro_usd",
    "model_key",
]
