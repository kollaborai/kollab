import assert from "node:assert/strict";
import test from "node:test";
import { PhoneTransport } from "../src/phonelink/phone-transport.ts";

test("PhoneTransport loads with Node's strip-only TypeScript runtime", () => {
  assert.equal(typeof PhoneTransport, "function");
});
