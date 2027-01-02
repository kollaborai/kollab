import { describe, expect, it, vi } from "vitest";
import type { EngineApi } from "@/api";
import { madePluginOf, startReview } from "./install";

const made = { id: `generated-${"a1".repeat(12)}`, filesSha256: "b2".repeat(32) };
const asked = (detail: unknown) => madePluginOf(new CustomEvent("kollab:add-made-plugin", { detail }));

describe("Add to Kollab for a plugin that Create Plugin made", () => {
  it("takes only a made plugin's id and digest from the event", () => {
    expect(asked({ ...made, extra: 1 })).toEqual(made);
    for (const wrong of [null, "x", {}, { ...made, id: "manucraft" }, { ...made, id: `../${made.id}` }, { ...made, filesSha256: "short" }]) expect(asked(wrong)).toBeNull();
  });

  it("asks for the review of exactly those files", async () => {
    const json = vi.fn(async (_path: string, _init?: RequestInit) => ({ job_id: "a".repeat(32), status: "staging" }));
    const job = await startReview({ json } as unknown as EngineApi, { action: "install", made, url: "", gitRef: "" });
    expect(job.status).toBe("staging");
    expect(json.mock.calls[0][0]).toBe(`/plugins/made/${made.id}/install`);
    expect(JSON.parse(String(json.mock.calls[0][1]?.body))).toEqual({ files_sha256: made.filesSha256 });
  });
});
