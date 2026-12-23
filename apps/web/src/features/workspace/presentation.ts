import type { components } from "@aiel/api-contract";

// How the Workspace words what the API reports (Task 3.9.2 visual refinement).
// The backend catalog stays the only source of what exists and what is
// available: nothing here adds, enables or ranks a model or a policy. These
// maps only give known identifiers a human name; an identifier they do not know
// gets a neutral name derived from what the API sent, never a guess about its
// abilities. The original identifiers are what the application state and every
// later request carry; labels are for display only.

type Schemas = components["schemas"];
export type Policy = Schemas["ModelCatalog"]["policies"][number];
export type Provider = Schemas["CatalogModel"]["provider"];
export type UnavailableReason = NonNullable<
  Schemas["CatalogModel"]["unavailable_reason"]
>;

export interface Described {
  readonly label: string;
  readonly description: string;
}

// Verified against the router (Block 3.7, `app/infrastructure/llm/router.py`):
// - rule.cost_first: the cheapest eligible model for the request;
// - rule.balanced: the preferred model if eligible, else the cheapest eligible;
// - budget.aware: the balanced choice if it fits the remaining budget, else the
//   cheapest model that fits, else the request is refused.
// `Record<Policy, …>` makes a policy added to the contract a compile error here.
const POLICIES: Readonly<Record<Policy, Described>> = {
  "rule.cost_first": {
    label: "Cost optimized",
    description: "Uses the lowest-cost model that can answer your request.",
  },
  "rule.balanced": {
    label: "Balanced",
    description:
      "Uses the preferred model when it is available, otherwise the lowest-cost one.",
  },
  "budget.aware": {
    label: "Budget aware",
    description:
      "Prefers the balanced choice, and switches to a cheaper model that fits your remaining budget.",
  },
};

const NEUTRAL_POLICY: Described = {
  label: "Other routing policy",
  description: "A routing policy offered by the service.",
};

function isKnownPolicy(id: string): id is Policy {
  return Object.hasOwn(POLICIES, id);
}

/** The words for a routing policy; a neutral fallback for an unknown one. */
export function policyPresentation(id: string): Described {
  return isKnownPolicy(id) ? POLICIES[id] : NEUTRAL_POLICY;
}

const PROVIDERS: Readonly<Record<Provider, string>> = {
  openai: "OpenAI",
  anthropic: "Anthropic",
};

/** The provider's name; the API's own word for an unknown provider. */
export function providerLabel(provider: string): string {
  return Object.hasOwn(PROVIDERS, provider)
    ? PROVIDERS[provider as Provider]
    : provider;
}

// Display names of the catalog models known today, by catalog key. Versions stay
// distinguishable. A model the catalog gains is shown by its public name until
// it is added here.
const MODELS: Readonly<Record<string, string>> = {
  "openai:gpt-6-luna": "GPT-6 Luna",
  "openai:gpt-6.2-sol": "GPT-6.2 Sol",
  "anthropic:claude-haiku-5-5": "Claude Haiku 5.5",
  "anthropic:claude-sonnet-5-5": "Claude Sonnet 5.5",
};

/** A model's display name from its catalog key and public name. */
export function modelLabel(key: string, name: string): string {
  return Object.hasOwn(MODELS, key) ? (MODELS[key] ?? name) : name;
}

/**
 * A model's display name from its catalog key alone (an answer records the key):
 * the known name, else the part after the provider prefix, else a neutral word.
 */
export function modelLabelFromKey(key: string): string {
  if (Object.hasOwn(MODELS, key)) return MODELS[key] ?? "Model";
  const name = key.split(":").slice(1).join(":");
  return name === "" ? "Model" : name;
}

const UNAVAILABLE: Readonly<Record<UnavailableReason, string>> = {
  model_not_enabled: "Not available yet",
  model_not_allowed: "Not available for your account",
  provider_not_approved_for_data: "Not approved for private data",
  capability_missing: "Missing a required capability",
  provider_not_configured: "Temporarily unavailable",
};

/** Why a model cannot be chosen, briefly; neutral for an unknown reason. */
export function unavailableLabel(reason: string | null): string {
  return reason !== null && Object.hasOwn(UNAVAILABLE, reason)
    ? UNAVAILABLE[reason as UnavailableReason]
    : "Currently unavailable";
}

const ROUTING_REASONS: Readonly<Record<string, string>> = {
  manual_selection: "Chosen by you",
  cheapest_eligible: "Lowest cost among the available models",
  preferred_eligible: "Preferred model",
  preferred_ineligible_cheapest:
    "Preferred model unavailable; lowest-cost model used",
  budget_fit_preferred: "Preferred model, within your remaining budget",
  budget_fit_cheapest: "Lowest-cost model within your remaining budget",
};

/** A routing reason in words; undefined (nothing shown) for an unknown one. */
export function routingReasonLabel(code: string): string | undefined {
  return Object.hasOwn(ROUTING_REASONS, code)
    ? ROUTING_REASONS[code]
    : undefined;
}

const TERMINAL: Readonly<Record<string, string>> = {
  cancel_requested: "it was stopped on request",
  client_disconnected: "the connection closed",
  deadline_exceeded: "the time limit was reached",
  interrupted: "it was interrupted",
  provider_timeout: "the provider did not answer in time",
  provider_error: "the provider reported an error",
  provider_overloaded: "the provider was busy",
  provider_rate_limited: "the provider was busy",
  provider_stream_interrupted: "the stream was interrupted",
  incomplete_output: "the answer was cut short",
};

/** Why a run ended early, in words; undefined for an unknown code. */
export function terminalReason(code: string): string | undefined {
  return Object.hasOwn(TERMINAL, code) ? TERMINAL[code] : undefined;
}
