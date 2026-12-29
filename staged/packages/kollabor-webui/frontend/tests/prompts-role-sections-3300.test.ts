// Run: npx vitest run tests/prompts-role-sections-3300.test.ts
import { describe, expect, it } from "vitest";

import { includedTotals, roleGroups, variantOf } from "../src/components/prompts/prompts-model";
import type { PromptSection } from "../src/prompts-api";
import { FIXTURE_LIBRARIES, FIXTURE_ROLE_SECTIONS } from "./fixtures/prompts";

const rows = (sections: PromptSection[]) =>
  roleGroups(sections, FIXTURE_LIBRARIES, variantOf(null, "all")).flatMap((group) => group.rows);

describe("a role is offered only the Defaults its prompt includes (#3300)", () => {
  // Team Lead's prompt has no coding sections; "notifications" stands in for one here.
  const teamLead = FIXTURE_ROLE_SECTIONS.filter((section) => section.key !== "notifications");

  it("leaves out a section the role never sends, from the rows and the total", () => {
    expect(rows(FIXTURE_ROLE_SECTIONS).map((row) => row.id)).toContain("defaults:notifications");
    expect(rows(teamLead).map((row) => row.id)).not.toContain("defaults:notifications");
    const total = (sections: PromptSection[]) =>
      includedTotals(roleGroups(sections, FIXTURE_LIBRARIES, variantOf(null, "all"))).tokens;
    expect(total(FIXTURE_ROLE_SECTIONS) - total(teamLead)).toBe(168);
  });

  it("does not take the role's own file for a shared section with the same name", () => {
    const own = { ...FIXTURE_ROLE_SECTIONS.find((section) => section.key === "notifications")!, source_path: "agents/team-lead/sections/notifications.md" };
    const ids = rows([...teamLead, own]).map((row) => row.id);
    expect(ids).toContain("role:notifications");
    expect(ids).not.toContain("defaults:notifications");
  });

  it("always offers the per-turn context and the person's own libraries", () => {
    const ids = rows([]).map((row) => row.id);
    expect(ids).toEqual(["local-lite:tool-workflow-lite", "defaults:01-session-context"]);
  });
});
