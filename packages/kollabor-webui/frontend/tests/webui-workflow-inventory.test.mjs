import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { browserSuites } from "../scripts/browser-acceptance-runner.mjs";
import { controlCandidateKeys, extractControlCandidates, inventoryControls } from "../scripts/inventory-webui-controls.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("the workflow inventory maps every parallel browser suite and names live limitations", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  assert.equal(inventory.version, 1);
  assert.ok(Array.isArray(inventory.workflows) && inventory.workflows.length > 0);

  const bySuite = new Map();
  for (const workflow of inventory.workflows) {
    assert.ok(workflow.name, "each workflow needs a name");
    assert.ok(workflow.controls?.length, `${workflow.name} must identify its controls or route`);
    assert.ok(workflow.states?.length, `${workflow.name} must identify states or actions`);
    assert.ok(["automated", "partial", "manual"].includes(workflow.status), `${workflow.name} has an invalid status`);
    assert.ok(workflow.coverage?.length, `${workflow.name} must link tests or explain its limitation`);
    for (const suiteName of workflow.suites ?? []) {
      assert.ok(browserSuites.some((suite) => suite.name === suiteName), `${workflow.name} references unknown suite ${suiteName}`);
      bySuite.set(suiteName, (bySuite.get(suiteName) ?? 0) + 1);
    }
    if (workflow.status === "manual") {
      assert.ok(workflow.limitation, `${workflow.name} needs an explicit live/manual limitation`);
    }
  }

  assert.deepEqual(
    browserSuites.map(({ name }) => name).filter((name) => !bySuite.has(name)),
    [],
    "every registered CI browser suite must appear in the maintained workflow inventory",
  );
  assert.ok(inventory.limitations.some((item) => /real remote services/i.test(item)));
  assert.ok(inventory.limitations.some((item) => /physical devices/i.test(item)));
  assert.ok(inventory.limitations.some((item) => /third-party accounts/i.test(item)));
});

test("the Records browser proof appears in the workflow inventory", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  assert.ok(
    inventory.workflows.some((workflow) => workflow.suites?.includes("trajectory-records")),
    "Records pagination and refresh must appear in the workflow inventory",
  );
});

test("every static control candidate has an explicit inventory disposition", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const audit = inventory.staticControlCandidates;
  assert.equal(audit?.status, "manual", "unverified static candidates must remain an explicit manual gap");
  assert.ok(audit.limitation, "the candidate audit must explain the runtime reachability limitation");
  const discovered = controlCandidateKeys((await inventoryControls(frontendRoot)).candidates).sort();
  assert.deepEqual(audit.candidates, discovered, "every source candidate must have a checked inventory disposition; run npm run inventory:workflow in packages/kollabor-webui/frontend and review the diff");
});

test("the dirty tab save control has an explicit inventory disposition", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  assert.ok(
    inventory.staticControlCandidates.candidates.includes("src/components/code/tab-bar.tsx:SaveAddFilled:1"),
    "the dirty tab save control must remain covered by the workflow inventory",
  );
});

test("plugin install CSS warning candidates have explicit inventory dispositions", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const files = new Set(["src/plugins/install.tsx", "src/plugins/install-css-warning.test.tsx"]);
  const allCandidates = (await inventoryControls(frontendRoot)).candidates;
  const discovered = controlCandidateKeys(allCandidates)
    .filter((_, index) => files.has(allCandidates[index].file))
    .sort();
  const inventoried = inventory.staticControlCandidates.candidates
    .filter((candidate) => [...files].some((file) => candidate.startsWith(`${file}:`)));

  assert.deepEqual(inventoried, discovered, "the plugin CSS warning files need explicit control inventory dispositions");
});

test("the issue 1680 regression fixture has explicit inventory dispositions", async () => {
  const filename = "src/components/shell/issue_1680_remove_who_is_online.test.tsx";
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const candidates = (await inventoryControls(frontendRoot)).candidates;
  const sourceCandidates = extractControlCandidates(await readFile(path.join(frontendRoot, filename), "utf8"), filename);
  const candidateKeys = controlCandidateKeys(candidates);
  const discovered = candidateKeys.filter((_, index) => candidates[index].file === filename).sort();
  const inventoried = inventory.staticControlCandidates.candidates.filter((candidate) => candidate.startsWith(`${filename}:`));

  assert.ok(sourceCandidates.length > 0, "the issue regression fixture must expose static control candidates");
  assert.deepEqual(inventoried, discovered, "the fixture's static control candidates must have checked dispositions");
});

test("the responsive Session Controls panel has an inventory entry", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  assert.ok(
    inventory.workflows.some((workflow) => workflow.controls.some((control) => /session controls button and session panel/i.test(control))),
    "the reachable Session Controls button and session panel need a coverage status",
  );
});

test("permission prompt decisions and states have an inventory entry", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const workflow = inventory.workflows.find((item) => item.name === "Permission decision prompts");
  assert.ok(workflow, "reachable permission prompts need their own workflow entry");
  for (const control of ["Allow once", "Allow session", "Deny", "Allow Session", "Allow Project", "Always Allow Edits"]) {
    assert.ok(workflow.controls.includes(control), `${control} must have a coverage status`);
  }
  for (const state of ["disabled while submitting", "submission error", "resolved prompt"]) {
    assert.ok(workflow.states.includes(state), `${state} must be inventoried`);
  }
  assert.ok(["automated", "partial", "manual"].includes(workflow.status));
  assert.ok(workflow.coverage.length > 0);
  if (workflow.status === "manual") assert.ok(workflow.limitation);
});

test("the chat attachment control has an explicit inventory status", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const workflow = inventory.workflows.find((item) => item.name === "Chat attachments");
  assert.ok(workflow, "the reachable Add Attachment control needs its own workflow entry");
  assert.ok(workflow.controls.includes("Add Attachment"));
  assert.ok(workflow.states.includes("disabled"));
  assert.ok(["automated", "partial", "manual"].includes(workflow.status));
  assert.ok(workflow.coverage.length > 0);
  if (workflow.status === "manual") assert.ok(workflow.limitation);
});

test("reachable controls remain represented in the workflow inventory", async () => {
  const inventory = JSON.parse(await readFile(path.join(frontendRoot, "tests/webui-workflow-inventory.json"), "utf8"));
  const requiredControls = [
    ["Learn topic content and walkthrough", "walkthrough playback"],
    ["Responsive navigation sidebar", "SidebarTrigger"],
  ];

  for (const [workflowName, control] of requiredControls) {
    const workflow = inventory.workflows.find((item) => item.name === workflowName);
    assert.ok(workflow?.controls.includes(control), `${control} needs an inventory coverage status`);
  }
});
