// Fixture for the #1460 browser proof. The proof injects the inputs. This page runs each one through the
// console path (logPluginFailure) and shows the same redaction (redactPluginError) in a table for the screenshot.
import { logPluginFailure, redactPluginError } from "../../src/plugins/plugin-errors";

type ProofInput = { label: string; token: string };
type ProofRow = ProofInput & { output: string };

const inputs = (window as unknown as { __issue1460Inputs?: ProofInput[] }).__issue1460Inputs;
if (!inputs?.length) throw new Error("the #1460 proof must inject __issue1460Inputs before this page loads");

const rows: ProofRow[] = inputs.map(({ label, token }) => {
  logPluginFailure("Issue 1460 fixture", label, token);
  return { label, token, output: redactPluginError(token) };
});
(window as unknown as { __issue1460Rows?: ProofRow[] }).__issue1460Rows = rows;

const table = document.createElement("table");
const head = table.createTHead().insertRow();
for (const title of ["Case", "Input token", "Browser output"]) {
  const cell = document.createElement("th");
  cell.textContent = title;
  head.append(cell);
}
const body = table.createTBody();
for (const row of rows) {
  const tr = body.insertRow();
  tr.dataset.case = row.label;
  for (const value of [row.label, row.token, row.output]) tr.insertCell().textContent = value;
}
document.getElementById("root")!.append(table);
document.body.dataset.staged = "true";
