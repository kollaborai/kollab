import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import type { PanelField } from "../src/api";
import { FieldRenderer } from "../src/components/panels/FieldRenderer";

function renderValue(value: string): string {
  const field: PanelField = {
    path: "setup_note",
    type: "label",
    label: "Setup note",
    value,
    editable: false,
  };
  return renderToStaticMarkup(
    <FieldRenderer field={field} draft={{}} onChange={() => {}} />,
  );
}

test("plain read-only setting text does not use monospace", () => {
  expect(renderValue("Azure and advanced setups are configured in config.json."))
    .not.toMatch(/class="[^"]*font-mono/);
});

test("read-only setting paths use monospace", () => {
  expect(renderValue("~/.kollab/config.json"))
    .toMatch(/class="[^"]*font-mono/);
});
