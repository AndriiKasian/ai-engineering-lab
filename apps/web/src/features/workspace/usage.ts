import type { RunEvent } from "@/shared/api";

/**
 * The usage the interface shows for an answer, and only what the API states
 * (Task 3.9.4). Token counts are the provider's own, taken from the `run.completed`
 * event, which carries the final attempt's usage "as the provider reported it":
 * measured, not estimated. The API states no price or cost, and the interface has
 * no price list, so no cost is shown: a figure computed here would be invented.
 * Run time is the server's own stamps, admission to the end of the run.
 */
export interface RunUsage {
  readonly inputTokens: number;
  readonly outputTokens: number;
}

type CompletedEvent = Extract<RunEvent, { type: "run.completed" }>;

/** The usage of a completed run, or `null` when the event carries none. */
export function usageOfCompleted(
  usage: CompletedEvent["data"]["usage"],
): RunUsage | null {
  return usage === null
    ? null
    : { inputTokens: usage.input_tokens, outputTokens: usage.output_tokens };
}

const count = new Intl.NumberFormat("en-US");

export function usageText(usage: RunUsage): string {
  return `${count.format(usage.inputTokens)} input · ${count.format(usage.outputTokens)} output tokens`;
}

/**
 * How long the run took on the server, from its stamps; `null` if it has not
 * finished or the stamps cannot be read.
 */
export function runTimeText(
  admittedAt: string,
  finishedAt: string | null,
): string | null {
  if (finishedAt === null) return null;
  const ms = Date.parse(finishedAt) - Date.parse(admittedAt);
  if (!Number.isFinite(ms) || ms < 0) return null;
  const seconds = ms / 1000;
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  const whole = Math.round(seconds);
  return `${String(Math.floor(whole / 60))} min ${String(whole % 60)} s`;
}
