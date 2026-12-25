import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { controlCandidateKeys, inventoryControls } from "../scripts/inventory-webui-controls.mjs";

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const inventoryPath = path.join(frontendRoot, "tests/webui-workflow-inventory.json");
const voiceRoomFile = "src/voice/voice-room.tsx";

test("voice mute behavior has an explicit workflow inventory disposition", async () => {
  const inventory = JSON.parse(await readFile(inventoryPath, "utf8"));
  const workflow = inventory.workflows.find((item) => item.name === "Voice and PhoneLink");

  assert.ok(workflow, "voice mode needs its own workflow entry");
  for (const control of ["Mute microphone", "Unmute microphone"]) {
    assert.ok(workflow.controls.includes(control), `${control} needs a coverage status`);
  }
  for (const state of [
    "microphone muted while the voice session stays active",
    "microphone resumes in the existing voice session",
  ]) {
    assert.ok(workflow.states.includes(state), `${state} needs a coverage status`);
  }
  assert.equal(workflow.status, "manual", "physical microphone behavior must remain an explicit manual gap");
  assert.ok(workflow.limitation, "the workflow must retain its physical-device limitation");
});

test("voice room static candidates match the maintained control audit", async () => {
  const inventory = JSON.parse(await readFile(inventoryPath, "utf8"));
  const recorded = inventory.staticControlCandidates.candidates.filter((candidate) =>
    candidate.startsWith(`${voiceRoomFile}:`),
  );
  const candidates = (await inventoryControls(frontendRoot)).candidates;
  const discovered = controlCandidateKeys(candidates)
    .filter((_, index) => candidates[index].file === voiceRoomFile)
    .sort();

  assert.deepEqual(recorded, discovered, "voice room candidates need explicit inventory dispositions");
});
