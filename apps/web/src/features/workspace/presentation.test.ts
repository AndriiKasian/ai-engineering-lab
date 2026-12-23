import { describe, expect, it } from "vitest";

import {
  modelLabel,
  modelLabelFromKey,
  policyPresentation,
  providerLabel,
  routingReasonLabel,
  terminalReason,
  unavailableLabel,
} from "./presentation";
import { decodeChoice, encodeChoice, resolveChoice } from "./selection";

const model = (
  key: string,
  name: string,
  available = true,
  reason: string | null = null,
) =>
  ({
    key,
    provider: key.split(":")[0] ?? "x",
    name,
    available,
    unavailable_reason: reason,
    max_output_tokens: 1,
    context_window_tokens: 1,
  }) as never;

describe("routing policies", () => {
  it("have human labels and descriptions for every policy of the contract", () => {
    expect(policyPresentation("rule.cost_first").label).toBe("Cost optimized");
    expect(policyPresentation("rule.balanced").label).toBe("Balanced");
    expect(policyPresentation("budget.aware").label).toBe("Budget aware");
    for (const id of ["rule.cost_first", "rule.balanced", "budget.aware"]) {
      const { label, description } = policyPresentation(id);
      expect(description.length).toBeGreaterThan(20);
      expect(label).not.toContain(".");
      expect(label).not.toContain("_");
    }
  });

  it("describe what the router does, no more", () => {
    // Verified against app/infrastructure/llm/router.py.
    expect(policyPresentation("rule.cost_first").description).toMatch(
      /lowest-cost/,
    );
    expect(policyPresentation("rule.balanced").description).toMatch(
      /preferred model.*otherwise the lowest-cost/,
    );
    expect(policyPresentation("budget.aware").description).toMatch(
      /remaining budget/,
    );
  });

  it("use a neutral fallback for an unknown identifier, never the identifier", () => {
    for (const id of ["policy.future", "__proto__", "constructor", ""]) {
      const words = policyPresentation(id);
      expect(words.label).toBe("Other routing policy");
      expect(words.description).not.toContain(id === "" ? "\u0000" : id);
    }
  });
});

describe("models and providers", () => {
  it("name the known catalog models, keeping versions apart", () => {
    expect(modelLabel("openai:gpt-6-luna", "gpt-6-luna")).toBe("GPT-6 Luna");
    expect(modelLabel("openai:gpt-6.2-sol", "gpt-6.2-sol")).toBe("GPT-6.2 Sol");
    expect(modelLabel("anthropic:claude-haiku-5-5", "x")).toBe(
      "Claude Haiku 5.5",
    );
    expect(modelLabel("anthropic:claude-sonnet-5-5", "x")).toBe(
      "Claude Sonnet 5.5",
    );
    expect(modelLabelFromKey("anthropic:claude-haiku-5-5")).toBe(
      "Claude Haiku 5.5",
    );
  });

  it("fall back to the provider's public name, or a neutral word", () => {
    expect(modelLabel("lab:new-model-2", "new-model-2")).toBe("new-model-2");
    expect(modelLabel("constructor", "ctor")).toBe("ctor");
    expect(modelLabelFromKey("lab:new-model-2")).toBe("new-model-2");
    expect(modelLabelFromKey("garbage")).toBe("Model");
    expect(providerLabel("openai")).toBe("OpenAI");
    expect(providerLabel("anthropic")).toBe("Anthropic");
    expect(providerLabel("lab")).toBe("lab");
  });
});

describe("explanations", () => {
  it("say why a model is unavailable in plain words, neutral when unknown", () => {
    for (const code of [
      "model_not_enabled",
      "model_not_allowed",
      "provider_not_approved_for_data",
      "capability_missing",
      "provider_not_configured",
    ]) {
      const text = unavailableLabel(code);
      expect(text).not.toContain("_");
      expect(text).not.toBe("Currently unavailable");
    }
    expect(unavailableLabel("something_new")).toBe("Currently unavailable");
    expect(unavailableLabel(null)).toBe("Currently unavailable");
  });

  it("word routing reasons and early endings, saying nothing for unknown codes", () => {
    expect(routingReasonLabel("cheapest_eligible")).toBe(
      "Lowest cost among the available models",
    );
    expect(routingReasonLabel("manual_selection")).toBe("Chosen by you");
    expect(routingReasonLabel("brand_new_reason")).toBeUndefined();
    expect(terminalReason("provider_timeout")).toBe(
      "the provider did not answer in time",
    );
    expect(terminalReason("brand_new_code")).toBeUndefined();
  });
});

describe("the choice keeps the API's identifiers", () => {
  const catalog = {
    models: [
      model("openai:gpt-6-luna", "gpt-6-luna"),
      model(
        "anthropic:claude-haiku-5-5",
        "claude-haiku-5-5",
        false,
        "model_not_enabled",
      ),
    ],
    policies: ["rule.cost_first", "policy.future"],
  } as never;

  it("encodes and decodes without altering an identifier", () => {
    for (const choice of [
      { kind: "model", key: "openai:gpt-6-luna" },
      { kind: "policy", id: "rule.cost_first" },
      { kind: "policy", id: "policy.future" },
    ] as const) {
      expect(decodeChoice(encodeChoice(choice))).toEqual(choice);
    }
    expect(decodeChoice("neither")).toBeNull();
  });

  it("resolves to the identifier chosen, whatever its label", () => {
    const luna = resolveChoice(catalog, {
      kind: "model",
      key: "openai:gpt-6-luna",
    });
    expect(luna).toEqual({
      choice: { kind: "model", key: "openai:gpt-6-luna" },
      label: "GPT-6 Luna",
      available: true,
    });
    const policy = resolveChoice(catalog, {
      kind: "policy",
      id: "policy.future",
    });
    expect(policy.choice).toEqual({ kind: "policy", id: "policy.future" });
    expect(policy.label).toBe("Other routing policy");
  });

  it("defaults to the first available model, and to nothing if there is none", () => {
    expect(resolveChoice(catalog, null).choice).toEqual({
      kind: "model",
      key: "openai:gpt-6-luna",
    });
    const none = resolveChoice(
      {
        models: [model("a:b", "b", false, "model_not_enabled")],
        policies: ["rule.balanced"],
      } as never,
      null,
    );
    expect(none.choice).toBeNull();
  });

  it("keeps an unavailable choice and reports it as such, never replacing it", () => {
    const kept = resolveChoice(catalog, {
      kind: "model",
      key: "anthropic:claude-haiku-5-5",
    });
    expect(kept.choice).toEqual({
      kind: "model",
      key: "anthropic:claude-haiku-5-5",
    });
    expect(kept.available).toBe(false);
    expect(kept.label).toBe("Claude Haiku 5.5");
  });

  it("drops a choice the catalog no longer lists, and invents nothing", () => {
    const gone = resolveChoice(catalog, { kind: "model", key: "ghost:model" });
    expect(gone.choice).toEqual({ kind: "model", key: "openai:gpt-6-luna" });
    const ghostPolicy = resolveChoice(catalog, { kind: "policy", id: "ghost" });
    expect(ghostPolicy.choice?.kind).toBe("model");
  });
});
