import assert from "node:assert/strict";
import test from "node:test";
import { pickerControlNeedsApply } from "../src/components/panels/panel-model.ts";

test("choosing a device for the ChatGPT login waits for Apply", () => {
  assert.equal(pickerControlNeedsApply("connect", { type: "dropdown", path: "share_login" }), true);
  assert.equal(pickerControlNeedsApply("connect", { type: "dropdown", path: "level" }), false);
});
