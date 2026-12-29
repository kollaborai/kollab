import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "vitest";

const sheet = readFileSync(new URL("../src/components/agents/TeamLaunchSheet.tsx", import.meta.url), "utf8");

test("Launch Team header reserves close-button space for every pointer type", () => {
  const header = sheet.match(
    /<div className="([^"]*)">\s*<Button type="button" variant="ghost" size="sm" onClick=\{onBack\}[\s\S]*?<span className="text-muted-foreground ml-auto text-xs">\{team\.members\.length\} members<\/span>\s*<\/div>/,
  );

  assert.ok(header, "Launch Team navigation and member count share a header row");
  assert.match(header[1], /(?:^|\s)pr-12(?:\s|$)/);
  assert.doesNotMatch(header[1], /(?:^|\s)pointer-coarse:pr-12(?:\s|$)/);
});
