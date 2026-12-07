import assert from "node:assert/strict";
import { test } from "node:test";
import { getLearnTopic } from "../src/learn/catalog.ts";

test("PhoneLink lesson explains safe recovery for the installed app", () => {
  const workflow = getLearnTopic("phone-access").workflows.find(({ id }) => id === "link-a-phone");
  assert.ok(workflow, "phone-link workflow exists");

  const recovery = workflow.recovery.find(({ symptom }) =>
    symptom === "The installed phone app keeps reconnecting or its link was removed");
  assert.ok(recovery, "installed-app relink recovery is present");
  assert.match(recovery.action, /check that Kollab is running/);
  assert.match(recovery.action, /create a fresh invitation/);
  assert.match(recovery.action, /Scan QR Code/);
  assert.match(recovery.action, /pairing code and fingerprint/);
  assert.match(recovery.action, /not an ordinary browser/);
});
