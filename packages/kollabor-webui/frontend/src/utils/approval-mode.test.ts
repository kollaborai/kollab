import { describe, expect, it } from "vitest";
import { asksLessOften, formatApprovalMode, normalizeApprovalMode } from "./approval-mode";

describe("an approval mode the engine could not read", () => {
  it.each([null, undefined, ""])("shows as Unknown, not as Trust All (%s)", (value) => {
    expect(normalizeApprovalMode(value)).toBe("unknown");
    expect(formatApprovalMode(value)).toBe("Unknown");
  });

  it("still asks for Face ID before any mode is picked from it", () => {
    expect(asksLessOften("confirm_all", normalizeApprovalMode(null))).toBe(true);
    expect(asksLessOften("trust_all", normalizeApprovalMode(null))).toBe(true);
  });

  it("keeps the names of the known ones", () => {
    expect(["1", "2", "3", "4", "TRUST_ALL"].map(formatApprovalMode)).toEqual(["Default", "Confirm All", "Auto-Approve Edits", "Trust All", "Trust All"]);
  });
});
