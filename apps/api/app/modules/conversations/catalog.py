"""The model catalog a client may choose from (Task 3.9.2 prerequisite).

``GET /api/v1/models``: the Model Registry's models that the caller's principal
kind may use, with their present availability, and the automatic routing
policies the kind may select. Nothing here is a second source of truth:

- **Which models:** exactly those whose registry policy allows the principal kind
  (the filter of UI specification §5; a model a kind may never use is not listed).
- **Available or not:** the shared eligibility rules (``model_refusal``: enabled,
  allowed, private-data approval, streaming) and the gateway's provider
  configuration, the same checks admission applies before it writes anything. An
  unavailable model is still listed, with its safe refusal code, so a client can
  say why instead of hiding it. A manual selection of an unavailable model is
  refused by admission regardless of what a client displays.
- **Only safe metadata:** the key, the provider and public model name, the
  application's output cap for this kind and the provider's context window. No
  prices, versions, sources, policy internals, credentials or configuration.
"""

from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.infrastructure.llm.contracts import DATA_CLASS_FOR_PRINCIPAL, RefusalCode
from app.infrastructure.llm.eligibility import model_output_limit, model_refusal
from app.infrastructure.llm.registry import (
    ModelRegistry,
    PrincipalKind,
    Provider,
)
from app.infrastructure.llm.router import RoutingPolicy, RoutingPolicyTable

UnavailableReason = Literal[
    "model_not_enabled",
    "model_not_allowed",
    "provider_not_approved_for_data",
    "capability_missing",
    "provider_not_configured",
]


class CatalogModel(BaseModel):
    """One selectable model and whether it can serve the caller now."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(
        description='The model key to send as `model_key`: "<provider>:<model>".'
    )
    provider: Literal["openai", "anthropic"]
    name: str = Field(description="The provider's public model name.")
    available: bool = Field(
        description="Whether a run with this model is admissible for the caller now."
    )
    unavailable_reason: UnavailableReason | None = Field(
        description="A safe code when `available` is false; null otherwise."
    )
    max_output_tokens: int = Field(
        description="The output limit the application grants this caller's kind."
    )
    context_window_tokens: int


class ModelCatalog(BaseModel):
    """The caller's selectable models and automatic routing policies."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    models: list[CatalogModel]
    policies: list[Literal["rule.cost_first", "rule.balanced", "budget.aware"]] = Field(
        description="The automatic routing policies the caller may select."
    )


def build_catalog(
    registry: ModelRegistry,
    table: RoutingPolicyTable,
    kind: PrincipalKind,
    provider_configured: Callable[[Provider], bool],
) -> ModelCatalog:
    """The catalog for one principal kind (pure; the caller supplies the gateway
    availability)."""
    data_class = DATA_CLASS_FOR_PRINCIPAL[kind]
    models: list[CatalogModel] = []
    for entry in registry.entries():
        if entry.policy.max_output_tokens_for(kind) is None:
            continue  # this kind may never use the model
        refusal: RefusalCode | None = model_refusal(entry, kind, data_class, None)
        reason: UnavailableReason | None = None
        if refusal is not None:
            reason = refusal.value  # type: ignore[assignment]
        elif not provider_configured(entry.spec.provider):
            reason = "provider_not_configured"
        models.append(
            CatalogModel(
                key=entry.key,
                provider=entry.spec.provider.value,
                name=entry.spec.provider_model_id,
                available=reason is None,
                unavailable_reason=reason,
                max_output_tokens=model_output_limit(entry, kind),
                context_window_tokens=entry.spec.context_window_tokens,
            )
        )
    allowed = table.allowed[kind]
    return ModelCatalog(
        models=models,
        policies=[policy.value for policy in RoutingPolicy if policy in allowed],
    )
