import { describe, expect, it } from "vitest";

import { runTimeText, usageOfCompleted, usageText } from "./usage";

describe("token usage", () => {
  it("is exactly what the provider reported for the final attempt", () => {
    expect(
      usageOfCompleted({
        input_tokens: 239,
        cached_input_tokens: 10,
        output_tokens: 256,
        reasoning_tokens: 4,
      }),
    ).toEqual({ inputTokens: 239, outputTokens: 256 });
  });

  it("is nothing when the event carries none: no zero is invented", () => {
    expect(usageOfCompleted(null)).toBeNull();
  });

  it("is written as measured counts, with no cost", () => {
    const text = usageText({ inputTokens: 1234, outputTokens: 5 });
    expect(text).toBe("1,234 input · 5 output tokens");
    expect(text).not.toMatch(/\$|usd|cost|estimate/i);
    expect(usageText({ inputTokens: 0, outputTokens: 0 })).toBe(
      "0 input · 0 output tokens",
    );
  });
});

describe("run time", () => {
  const at = (s: string) => `2026-12-23T10:00:${s}Z`;

  it("is the server's admission to finish, in seconds below a minute", () => {
    expect(runTimeText(at("00.000"), at("02.584"))).toBe("2.6 s");
    expect(runTimeText(at("00.000"), at("00.040"))).toBe("0.0 s");
    expect(runTimeText(at("00.000"), at("59.949"))).toBe("59.9 s");
  });

  it("is written in minutes from one minute", () => {
    expect(runTimeText("2026-12-23T10:00:00Z", "2026-12-23T10:01:05Z")).toBe(
      "1 min 5 s",
    );
    expect(runTimeText("2026-12-23T10:00:00Z", "2026-12-23T10:12:00Z")).toBe(
      "12 min 0 s",
    );
  });

  it("is nothing for a run that has not finished or stamps that make no sense", () => {
    expect(runTimeText(at("00"), null)).toBeNull();
    expect(runTimeText(at("10"), at("05"))).toBeNull(); // negative
    expect(runTimeText("not a date", at("05"))).toBeNull();
    expect(runTimeText(at("00"), "not a date")).toBeNull();
  });
});
