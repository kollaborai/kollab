import { expect, it } from "vitest";
import { parseChangelog, storeChangelog } from "@/learn/changelog";

const CHANGELOG = `# Changelog

## [0.36.0] - 2026-12-23

### Added

- The iPhone app shows the \`Git\` page.
- The Android app shows the Git page,
  with the same tabs.

### Fixed

- A build for Google Play starts again.

## [0.35.0] - 2026-12-20

### Fixed

- A long reply keeps its place.
- Typed text is visible in an old
  android web view.

## [0.34.0] - 2026-12-12

### Fixed

- An older fix.
`;

it("holds the two shown releases, without entries that name another phone platform (#3394)", () => {
  const store = storeChangelog(CHANGELOG);
  expect(store).not.toMatch(/android|google play/i);
  expect(store).not.toContain("0.34.0");
  expect(store).not.toContain("with the same tabs");
  expect(parseChangelog(store)).toEqual([
    { version: "0.36.0", date: "2026-12-23", groups: [{ category: "Added", items: ["The iPhone app shows the Git page."] }] },
    { version: "0.35.0", date: "2026-12-20", groups: [{ category: "Fixed", items: ["A long reply keeps its place."] }] },
  ]);
});

it("leaves out a heading that names another phone platform, with its entries", () => {
  const store = storeChangelog(CHANGELOG.replace("### Added", "### Android\n\n- Faster startup.\n\n### Added"));
  expect(store).toBe(storeChangelog(CHANGELOG));
});

it.each([
  ["with a wider gap", "- A build for Google  Play starts again.\n"],
  ["with one half in code", "- A build for Google `Play` starts again.\n"],
  ["over two lines", "- A build for Google\n  Play starts again.\n"],
  ["in the entry of nested ones", "- Android setup:\n  - Tap the button.\n    Then wait.\n"],
  ["in a nested entry", "- On a phone:\n  - Tap the button.\n  - On Android, tap twice.\n"],
])("leaves out the whole entry that names one %s", (_where, entry) => {
  const extended = CHANGELOG.replace("- A build for Google Play starts again.\n", `${entry}- The last fix.\n`);
  const [release] = parseChangelog(storeChangelog(extended));
  expect(release.groups.at(-1)).toEqual({ category: "Fixed", items: ["The last fix."] });
});

it("keeps nested entries that name none", () => {
  const nested = CHANGELOG.replace("- A build for Google Play starts again.\n", "- On a phone:\n  - Tap the button.\n");
  const [release] = parseChangelog(storeChangelog(nested));
  expect(release.groups.at(-1)?.items).toEqual(["On a phone:", "Tap the button."]);
});

it.each(["## [Android preview] - 2026-12-24", "## [0.37.0] - Google Play"])("leaves out a release that is named after one: %s", (heading) => {
  const store = storeChangelog(CHANGELOG.replace("## [0.36.0]", `${heading}\n\n### Added\n\n- Faster startup.\n\n## [0.36.0]`));
  expect(store).toBe(storeChangelog(CHANGELOG));
});

it("leaves out a release that has nothing left to show", () => {
  const store = storeChangelog(CHANGELOG.replace("- The iPhone app shows the `Git` page.\n", ""));
  expect(parseChangelog(store).map((section) => section.version)).toEqual(["0.35.0", "0.34.0"]);
});

it("keeps every entry for the web UI and the desktop app", () => {
  expect(parseChangelog(CHANGELOG).map((section) => section.groups.flatMap((group) => group.items).length)).toEqual([3, 2]);
});
