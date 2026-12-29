import assert from "node:assert/strict";
import test from "node:test";
import { controlCandidateKeys, extractControlCandidates } from "../scripts/inventory-webui-controls.mjs";

const keys = (source) => controlCandidateKeys(extractControlCandidates(source, "src/example.tsx")).sort();
const source = (first, second) => `
function Composer() { return <div>${first}</div>; }
function ComposerDock() { return <div>${second}</div>; }
`;
const mergeLists = (base, a, b) => [...new Set([
  ...base.filter((key) => a.includes(key) && b.includes(key)),
  ...a.filter((key) => !base.includes(key)),
  ...b.filter((key) => !base.includes(key)),
])].sort();

test("independent component edits merge their inventories", () => {
  const base = keys(source('<p onClick={go}>one</p><p onClick={go}>two</p>', '<p onClick={go}>three</p>'));
  const a = keys(source('<p onClick={go}>one</p>', '<p onClick={go}>three</p>'));
  const b = keys(source('<p onClick={go}>one</p><p onClick={go}>two</p>', '<p onClick={go}>three</p><p onClick={go}>four</p>'));
  const combined = keys(source('<p onClick={go}>one</p>', '<p onClick={go}>three</p><p onClick={go}>four</p>'));
  assert.deepEqual(mergeLists(base, a, b), combined);
  assert.deepEqual(combined, ["src/example.tsx:Composer:p:1", "src/example.tsx:ComposerDock:p:1", "src/example.tsx:ComposerDock:p:2"]);
});

test("two components can add the same tag independently", () => {
  const base = keys(source('', ''));
  const a = keys(source('<button />', ''));
  const b = keys(source('', '<button />'));
  assert.deepEqual(mergeLists(base, a, b), keys(source('<button />', '<button />')));
});

test("movement keeps keys, while adding, removing and renaming controls changes them", () => {
  const before = keys(source('<button /><span>label</span>', ''));
  assert.deepEqual(keys(source('<span>label</span><button />', '')), before);
  assert.notDeepEqual(keys(source('<button /><input />', '')), before);
  assert.notDeepEqual(keys(source('', '')), before);
  assert.notDeepEqual(keys(source('<input />', '')), before);
});
