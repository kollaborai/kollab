import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { expect, it } from "vitest";

// openPage() gives every wait 120 s: a busy computer is slow, not wrong. A shorter limit on one wait brings the
// flaky failure of #3943 back.
it("keeps the learn browser suites on the shared wait limit", () => {
  const files = readdirSync(__dirname).filter((name) => /^learn-.*browser-acceptance\.mjs$/.test(name));
  expect(files).toContain("learn-notices-browser-acceptance.mjs");
  const short = files.flatMap((name) =>
    readFileSync(path.join(__dirname, name), "utf8").split("\n").flatMap((line, index) => {
      const limit = /\.waitFor\(.*\btimeout: ([\d_]+)/.exec(line)?.[1];
      return limit && Number(limit.replaceAll("_", "")) < 60_000 ? [`${name}:${index + 1} ${limit}`] : [];
    }),
  );
  expect(short).toEqual([]);
});
