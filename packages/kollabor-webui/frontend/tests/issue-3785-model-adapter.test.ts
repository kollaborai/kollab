import { describe, expect, it, vi } from "vitest";
import { ApiError, type EngineApi, type ModelChoice, type Session } from "../src/api";
import { applyModelChoice } from "../src/components/shell/model-choice";

const session = { session_id: "s", profile: "current" } as Session;
const choice = { profile: "Codex", provider: "acp", model: "model", effort: "high" } as ModelChoice;

describe("missing adapter during a model pick", () => {
  it.each(["codex-cli", "claude-code"])("preserves the %s adapter even when read-back fails", async (adapter) => {
    const api = {
      setSessionProfile: vi.fn().mockRejectedValue(new ApiError("Adapter missing", 503, { detail: "Adapter missing", code: "adapter_not_found", adapter })),
      getSession: vi.fn().mockRejectedValue(new Error("unavailable")),
    } as unknown as EngineApi;
    await expect(applyModelChoice(api, session, choice)).rejects.toMatchObject({ message: expect.stringContaining("Adapter missing"), adapter });
  });
  it("keeps the adapter with a successful read-back", async () => {
    const api = {
      setSessionProfile: vi.fn().mockRejectedValue(new ApiError("Adapter missing", 503, { code: "adapter_not_found", adapter: "codex-cli" })),
      getSession: vi.fn().mockResolvedValue(session),
    } as unknown as EngineApi;
    await expect(applyModelChoice(api, session, choice)).rejects.toMatchObject({ adapter: "codex-cli", session });
  });
});
