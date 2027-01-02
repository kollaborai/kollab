import { describe, expect, it } from "vitest";
import { ApiError } from "../src/api";
import { applyModelChoice } from "../src/components/shell/model-choice";

describe("missing adapter when choosing a model (#3786)", () => {
  it("retains the adapter error code after reading back the session", async () => {
    const session = { session_id: "s1", profile: "default", model: "other", effort: "" };
    const api = {
      setSessionProfile: async () => { throw new ApiError("Adapter missing", 422, { code: "adapter_not_found", adapter: "codex" }); },
      getSession: async () => session,
    } as never;
    await expect(applyModelChoice(api, session, { profile: "Codex", provider: "acp", model: "codex", effort: "" }))
      .rejects.toMatchObject({ code: "adapter_not_found", session });
  });
});
