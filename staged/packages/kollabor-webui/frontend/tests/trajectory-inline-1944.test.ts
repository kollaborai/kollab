import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "vitest";

const source = (file: string) =>
  readFileSync(resolve(import.meta.dirname, "../src/components/trajectory", file), "utf8");

const table = source("TrajectoryTable.tsx");
const waterfall = source("TrajectoryWaterfall.tsx");
const view = source("TrajectoryView.tsx");
const detail = source("TrajectoryRecordDetail.tsx");

test("table rows expose and toggle one expanded inline detail", () => {
  expect(table).toContain("aria-expanded={open}");
  expect(table).toContain("onSelect(open ? null : record.id)");
  expect(table).toContain("<TrajectoryRecordDetail record={record}");
});

test("waterfall rows expose and toggle the same selected record inline", () => {
  expect(waterfall).toContain("aria-expanded={selectable ? open : undefined}");
  expect(waterfall).toContain("onSelect(open ? null : id)");
  expect(waterfall).toContain("<TrajectoryRecordDetail record={record}");
});

test("Escape from an open detail closes it and restores row focus in both layouts", () => {
  expect(waterfall).toContain("rowRef.current?.focus()");
  expect(table).toContain("querySelector<HTMLButtonElement>(`[data-record-id=");
  expect(table).toContain("?.focus()");
});

test("one view selection is shared by both layouts and the side inspector is gone", () => {
  expect(view).toContain("const [selectedId, setSelectedId] = useState<string | null>(null)");
  expect(view).toContain("selectedId={selectedId}");
  expect(view).not.toContain("TrajectoryInspector");
  expect(view).not.toContain("<Sheet");
});

test("inline detail scrolls into view safely and bounds long text", () => {
  expect(detail).toContain('scrollIntoView({ block: "nearest" })');
  expect(detail).toContain("max-h-80");
  expect(detail).toContain("overflow-auto");
  expect(detail).toContain('role="region"');
  expect(detail).toContain('role="tablist"');
  expect(detail).toContain('label: "Input"');
  expect(detail).toContain('label: "Output"');
  expect(detail).toContain('label: "Thinking"');
});
