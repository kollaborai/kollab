import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({ parts: [] as Record<string, unknown>[] }));
vi.mock("@assistant-ui/react", () => ({
  useAuiState: (selector: (value: unknown) => unknown) => selector({ message: { parts: state.parts } }),
  useScrollLock: () => () => {},
}));
import { ToolGroupRoot, ToolGroupTrigger } from "../src/components/assistant-ui/tool-group";

const success = () => ({ type: "tool-call", toolName: "read_file", argsText: "{}", result: "ok", status: { type: "complete" }, timing: { startedAt: 0, completedAt: 100 } });
const failure = () => ({ ...success(), isError: true });
const render = (active = false) => renderToStaticMarkup(
  <ToolGroupRoot><ToolGroupTrigger count={state.parts.length} indices={state.parts.map((_, i) => i)} active={active} /></ToolGroupRoot>,
);

describe("tool group outcome summary", () => {
  beforeEach(() => { state.parts = []; });
  it("separates ten successful steps from one failure and retains preview and duration", () => {
    state.parts = [...Array.from({ length: 10 }, success), failure()];
    const html = render();
    expect(html).toContain("10 steps");
    expect(html).toContain("1 failed");
    expect(html).toContain("Read");
    expect(html).toContain("1.1s");
    expect(html).toContain("text-chart-2");
    expect(html).not.toContain("11 steps");
  });
  it("reports success and failure singulars separately", () => {
    state.parts = [success(), failure()];
    const html = render();
    expect(html).toContain("1 step");
    expect(html).toContain("1 failed");
    expect(html).toContain("text-chart-2");
  });
  it("shows all successes and no failures", () => {
    state.parts = [success(), success()];
    const html = render();
    expect(html).toContain("2 steps");
    expect(html).toContain("text-chart-2");
    expect(html).not.toContain("failed");
  });
  it("shows all failures without a success check", () => {
    state.parts = [failure(), failure()];
    const html = render();
    expect(html).toContain("2 failed");
    expect(html).not.toContain("text-chart-2");
    expect(html).not.toContain("2 steps");
  });
  it("excludes pending and incomplete calls while active", () => {
    state.parts = [success(), { ...success(), result: undefined, status: { type: "running" } }, { ...success(), status: { type: "incomplete" } }];
    const html = render(true);
    expect(html).toContain("tool-group-trigger-loader");
    expect(html).toContain("1 step");
    expect(html).not.toContain("3 steps");
  });
  it("uses result presence for missing status and does not count unknown parts", () => {
    state.parts = [{ ...success(), status: undefined, result: null }, { ...success(), status: undefined, result: undefined }];
    const html = render();
    expect(html).toContain("1 step");
    expect(html).not.toContain("2 steps");
  });
});
