import { expect, it } from "vitest";
import { EngineApi } from "../src/api";
import { PromptsApi } from "../src/prompts-api";

const incomplete = async () => Response.json({});

it("keeps missing settings lists out of the render path", async () => {
  const prompts = new PromptsApi({ request: incomplete });
  const api = new EngineApi();
  api.request = incomplete;
  await expect(prompts.listLibraries()).rejects.toThrow(/libraries/i);
  await expect(prompts.listSections("coder")).rejects.toThrow(/sections/i);
  await expect(prompts.getComposition("coder")).rejects.toThrow(/composition/i);
  await expect(api.listHubCronJobs()).rejects.toThrow(/jobs/i);
});

it("rejects missing roles and section lists while allowing an empty catalog", async () => {
  for (const data of [{ libraries: [] }, { libraries: [{}], roles: [] }]) {
    const api = new PromptsApi({ request: async () => Response.json(data) });
    await expect(api.listLibraries()).rejects.toThrow(/libraries/i);
  }
  const empty = { libraries: [], roles: [] };
  const api = new PromptsApi({ request: async () => Response.json(empty) });
  await expect(api.listLibraries()).resolves.toEqual(empty);
});
