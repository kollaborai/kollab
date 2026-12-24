import { describe, expect, it } from "vitest";

import { containsSensitiveText, redactPluginError } from "./plugin-errors";

describe("19-character GitHub token redaction", () => {
  it.each([`ghp_${"A".repeat(18)}a`, `ghp_${"a".repeat(18)}A`])(
    "redacts mixed-case token %s",
    (token) => {
      expect(containsSensitiveText(token)).toBe(true);
      expect(redactPluginError(token)).toBe("[redacted]");
    },
  );

  it.each([`ghp_${"A".repeat(19)}`, `ghp_${"a".repeat(19)}`])(
    "preserves identical 19-character lookalike %s",
    (token) => {
      expect(containsSensitiveText(token)).toBe(false);
      expect(redactPluginError(token)).toBe(token);
    },
  );

  it("redacts a 20-character identical suffix", () => {
    const token = `ghp_${"A".repeat(20)}`;

    expect(containsSensitiveText(token)).toBe(true);
    expect(redactPluginError(token)).toBe("[redacted]");
  });
});
