import { useQuery } from "@tanstack/react-query";

import type { ApiClient } from "@/shared/api";

import { modelLabel, policyPresentation } from "./presentation";
import { modelsQuery, type ModelCatalog } from "./queries";

/**
 * What the user chose for the next message, by the API's own identifiers (a
 * catalog model key or a catalog policy); these, not their labels, are what a
 * request will carry.
 */
export type Choice =
  | { readonly kind: "model"; readonly key: string }
  | { readonly kind: "policy"; readonly id: string };

export interface Resolved {
  /** The choice in effect: the user's if the catalog still lists it. */
  readonly choice: Choice | null;
  /** Its display name; empty when there is no choice. */
  readonly label: string;
  /** Whether a run with it is admissible now, as the catalog reports. */
  readonly available: boolean;
}

const NONE: Resolved = { choice: null, label: "", available: false };

/**
 * The choice in effect, from the catalog alone. A choice the catalog still
 * lists is kept even if it has become unavailable (it is then reported as such,
 * never replaced by another model). With no choice, or one the catalog no
 * longer lists, the first available model is the default; if there is none,
 * nothing is chosen. Nothing is added to what the catalog returned.
 */
export function resolveChoice(
  catalog: ModelCatalog,
  stored: Choice | null,
): Resolved {
  if (stored?.kind === "model") {
    const model = catalog.models.find((m) => m.key === stored.key);
    if (model) {
      return {
        choice: stored,
        label: modelLabel(model.key, model.name),
        available: model.available,
      };
    }
  }
  if (stored?.kind === "policy") {
    const id = catalog.policies.find((policy) => policy === stored.id);
    if (id !== undefined) {
      return {
        choice: stored,
        label: policyPresentation(id).label,
        available: true,
      };
    }
  }
  const first = catalog.models.find((m) => m.available);
  return first
    ? {
        choice: { kind: "model", key: first.key },
        label: modelLabel(first.key, first.name),
        available: true,
      }
    : NONE;
}

/** The catalog query and the choice in effect (shared cache: one request). */
export function useResolvedChoice(client: ApiClient, stored: Choice | null) {
  const query = useQuery(modelsQuery(client));
  const resolved = query.data ? resolveChoice(query.data, stored) : NONE;
  return { query, resolved };
}

const MODEL_PREFIX = "model:";
const POLICY_PREFIX = "policy:";

/** A choice as the select control's value (the identifiers stay intact). */
export function encodeChoice(choice: Choice): string {
  return choice.kind === "model"
    ? `${MODEL_PREFIX}${choice.key}`
    : `${POLICY_PREFIX}${choice.id}`;
}

export function decodeChoice(value: string): Choice | null {
  if (value.startsWith(MODEL_PREFIX)) {
    return { kind: "model", key: value.slice(MODEL_PREFIX.length) };
  }
  if (value.startsWith(POLICY_PREFIX)) {
    return { kind: "policy", id: value.slice(POLICY_PREFIX.length) };
  }
  return null;
}
