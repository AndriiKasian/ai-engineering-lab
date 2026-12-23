import { Sparkles } from "lucide-react";

import type { ApiClient } from "@/shared/api";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from "@/shared/ui/select";

import {
  modelLabel,
  policyPresentation,
  providerLabel,
  unavailableLabel,
} from "./presentation";
import {
  decodeChoice,
  encodeChoice,
  useResolvedChoice,
  type Choice,
} from "./selection";

/**
 * Model and routing selection for the next message, from the catalog the API
 * returns (`GET /api/v1/models`) and nothing else: models are listed with their
 * availability and, when unavailable, a short reason (and cannot be chosen);
 * automatic routing policies are listed with what they do. A chosen model is
 * never replaced by another. The choice is local until sending exists
 * (Task 3.9.3).
 */
export function ModelPicker({
  client,
  choice,
  onChoose,
}: {
  client: ApiClient;
  choice: Choice | null;
  onChoose: (choice: Choice) => void;
}) {
  const { query, resolved } = useResolvedChoice(client, choice);

  if (query.isPending) {
    return (
      <p role="status" className="text-xs text-muted-foreground">
        Loading models…
      </p>
    );
  }
  if (query.data === undefined) {
    return (
      <p role="alert" className="text-xs text-destructive">
        Models could not be loaded.{" "}
        <button
          type="button"
          className="underline underline-offset-2"
          onClick={() => void query.refetch()}
        >
          Try again
        </button>
      </p>
    );
  }

  const { models, policies } = query.data;
  if (models.length === 0 && policies.length === 0) {
    return (
      <p className="text-xs text-muted-foreground">
        No models are offered to you.
      </p>
    );
  }
  return (
    <Select
      value={resolved.choice ? encodeChoice(resolved.choice) : ""}
      onValueChange={(value) => {
        const next = decodeChoice(value);
        if (next !== null) onChoose(next);
      }}
    >
      <SelectTrigger aria-label="Model and routing" className="w-full sm:w-64">
        <span className="flex min-w-0 items-center gap-2">
          <Sparkles
            aria-hidden="true"
            className="size-4 shrink-0 text-primary"
          />
          <SelectValue placeholder="No model available">
            {resolved.label}
            {resolved.choice !== null && !resolved.available
              ? " (unavailable)"
              : ""}
          </SelectValue>
        </span>
      </SelectTrigger>
      <SelectContent align="end">
        {models.length > 0 ? (
          <SelectGroup>
            <SelectLabel>Models</SelectLabel>
            {models.map((model) => (
              <SelectItem
                key={model.key}
                value={encodeChoice({ kind: "model", key: model.key })}
                disabled={!model.available}
                description={
                  model.available
                    ? providerLabel(model.provider)
                    : `${providerLabel(model.provider)} · ${unavailableLabel(model.unavailable_reason)}`
                }
              >
                {modelLabel(model.key, model.name)}
              </SelectItem>
            ))}
          </SelectGroup>
        ) : null}
        {models.length > 0 && policies.length > 0 ? <SelectSeparator /> : null}
        {policies.length > 0 ? (
          <SelectGroup>
            <SelectLabel>Automatic routing</SelectLabel>
            {policies.map((policy) => {
              const words = policyPresentation(policy);
              return (
                <SelectItem
                  key={policy}
                  value={encodeChoice({ kind: "policy", id: policy })}
                  description={words.description}
                >
                  {words.label}
                </SelectItem>
              );
            })}
          </SelectGroup>
        ) : null}
      </SelectContent>
    </Select>
  );
}
