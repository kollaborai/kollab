// Run: node --test tests/appearance-errors-2629.test.ts (Node 24 strips the types).
// The engine answers a refused appearance save with detail {code, field}; the Save row says what happened and what to do.
import assert from "node:assert/strict";
import test from "node:test";
import { ApiError, appearanceErrorText } from "../src/api.ts";

const refused = (status: number, statusText: string, detail: unknown) =>
  new ApiError(statusText, status, { detail });

test("a look over the size limit says to remove picks", () => {
  const text = appearanceErrorText(refused(422, "Unprocessable Content", { code: "appearance_too_large", field: "gems" }));
  assert.equal(text, "This look has too many picks to save. Remove some characters or hats, then Save again.");
});

test("a character or hat that is no longer installed says to pick another", () => {
  const text = appearanceErrorText(
    refused(422, "Unprocessable Content", { code: "invalid_mascot_reference", field: "gems.lapis.character" }),
  );
  assert.equal(text, "A character or hat in this look is no longer installed. Pick another one, then Save again.");
});

test("an invalid look says how to start over, without engine terms", () => {
  const text = appearanceErrorText(refused(400, "Bad Request", { code: "invalid_appearance", field: "revision is required" }));
  assert.equal(text, "This look could not be saved. Reload this page, then redo your picks and Save.");
});

test("a damaged looks file names the file to fix or move", () => {
  const text = appearanceErrorText(
    refused(409, "Conflict", { code: "appearance_unreadable", field: "~/.kollab/hub/appearance.json" }),
  );
  assert.equal(
    text,
    "Kollab can't read the file that keeps saved looks, so it won't save over it. "
      + "Fix or move ~/.kollab/hub/appearance.json, then Save again.",
  );
});

test("other failures keep their own message", () => {
  assert.equal(appearanceErrorText(new Error("failed to fetch")), "Failed to fetch");
  assert.equal(appearanceErrorText(new ApiError("Not Found", 404, { detail: "Not Found" })), "Not Found");
});
