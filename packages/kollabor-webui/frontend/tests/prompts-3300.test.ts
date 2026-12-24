import { expect, it } from "vitest";
import { roleGroups, variantOf } from "../src/components/prompts/prompts-model";
import { FIXTURE_COMPOSITION, FIXTURE_LIBRARIES, FIXTURE_ROLE_SECTIONS } from "./fixtures/prompts";

it("offers only defaults in the role prompt while retaining user libraries", () => {
  const rows = roleGroups(FIXTURE_ROLE_SECTIONS, FIXTURE_LIBRARIES, variantOf(FIXTURE_COMPOSITION, "all"))
    .flatMap((group) => group.rows);
  expect(rows.some((row) => row.id === "defaults:tool-workflow")).toBe(true);
  expect(rows.some((row) => row.id === "defaults:notifications")).toBe(false);
  expect(rows.some((row) => row.id === "local-lite:tool-workflow-lite")).toBe(true);
});
