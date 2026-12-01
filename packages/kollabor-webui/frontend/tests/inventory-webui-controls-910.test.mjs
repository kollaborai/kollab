import assert from "node:assert/strict";
import test from "node:test";
import { extractControlCandidates } from "../scripts/inventory-webui-controls.mjs";

test("discovers custom inputs and event-driven components as control candidates", () => {
  const source = `<><Input aria-label="Search apps" onChange={search} /><SidebarToggle label="Files sidebar" onClick={toggle} /></>`;
  const found = extractControlCandidates(source, "src/example.tsx");
  assert.deepEqual(found.map(({ tag }) => tag), ["Input", "SidebarToggle"]);
});
