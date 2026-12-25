import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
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

test("PhoneLink feature documentation preserves installed-app recovery guidance", () => {
  const docs = readFileSync(new URL("../../../../docs/features/learn.md", import.meta.url), "utf8");
  const phoneLink = docs.split(/^## PhoneLink\s*$/m)[1]?.split(/^## /m)[0] ?? "";
  const recovery = phoneLink.match(
    /If the installed phone app keeps reconnecting,[\s\S]*?(?=\n\n|$)/,
  );

  assert.ok(recovery, "installed-app relink recovery is present in the PhoneLink feature docs");
  assert.match(recovery[0], /check that Kollab is running/);
  assert.match(recovery[0], /fresh invitation/);
  assert.match(recovery[0], /Scan QR Code/);
  assert.match(recovery[0], /pairing code and fingerprint/);
  assert.match(recovery[0], /not available in an ordinary\s+browser/);
});
