import assert from "node:assert/strict";
import { test } from "vitest";

test("team reporting tree does not repeat Lead as the lead member's role", async () => {
  const { teamRowRoleLabel } = await import("../src/components/agents/team-model.ts");
  assert.equal(typeof teamRowRoleLabel, "function");
  const lead = { member: { role: "Lead" }, lead: true };
  const planner = { member: { role: "Planner" }, lead: true };

  assert.equal(teamRowRoleLabel(lead, "Agent"), null);
  assert.equal(teamRowRoleLabel(planner, "Agent"), "Planner");
  assert.equal(teamRowRoleLabel({ member: { role: "" }, lead: false }, "Agent"), "Agent");
});
