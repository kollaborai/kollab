import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");

const css = () => read("src/styles.css");

describe("iPhone web UI rough edges (#2162)", () => {
  it("resizes the app shell above the iOS keyboard", () => {
    expect(read("src/App.tsx")).toMatch(/visualViewport/);
  });

  it("keeps the viewport zoomable while asking Android to resize for its keyboard", () => {
    expect(read("index.html")).toMatch(/interactive-widget=resizes-content/);
    expect(read("index.html")).not.toMatch(/user-scalable\s*=\s*no/i);
  });

  it("prevents iOS focus zoom on all editable controls on touch devices", () => {
    expect(css()).toMatch(/pointer:\s*coarse/);
    expect(css()).toMatch(/font-size:\s*16px\s*!important/);
  });

  it("reserves all safe-area edges for the app shell and composer", () => {
    const styles = css();
    expect(styles).toMatch(/safe-area-inset-left/);
    expect(styles).toMatch(/safe-area-inset-right/);
    expect(styles).toMatch(/safe-area-inset-bottom/);
    expect(read("src/components/assistant-ui/thread.tsx")).toMatch(/safe-bottom/);
  });

  it("keeps terminal polling idle while the page is hidden", () => {
    expect(read("src/components/terminal/terminal-http-socket.ts")).toMatch(/visibilitychange/);
  });

  it("pauses terminal polling while another session view is selected", () => {
    expect(read("src/App.tsx")).toMatch(/pollingEnabled=\{shown === "terminal"\}/);
    expect(read("src/components/terminal/TerminalView.tsx")).toMatch(/useTerminalWsConnection\(\{ sessionId, workspace, pollingEnabled \}\)/);
  });

  it("shows sidebar actions on touch devices and gives sidebar controls 44px targets", () => {
    expect(read("src/components/ui/sidebar.tsx")).toMatch(/pointer:\s*fine/);
    expect(read("src/components/shell/AppSidebar.tsx")).toMatch(/pointer-coarse:min-h-11/);
    expect(read("src/components/ui/hover-help.tsx")).toMatch(/pointer-coarse:min-h-11/);
  });

  it("makes title-only help available without hover", () => {
    expect(read("src/App.tsx")).not.toMatch(/title=\{sessionLabel\}/);
    expect(read("src/components/shell/SessionPanel.tsx")).not.toMatch(/title=\{session\.session_id\}/);
  });

  it("keeps long session headings fully visible on touch screens", () => {
    const app = read("src/App.tsx");
    const appHeadingClasses = app.match(/<span className="([^"]+)" aria-label=\{sessionLabel\}>/)?.[1].split(/\s+/);
    expect(appHeadingClasses).toContain("break-words");
    expect(appHeadingClasses).not.toContain("truncate");

    const sessionPanel = read("src/components/shell/SessionPanel.tsx");
    const panelHeadingClasses = sessionPanel.match(/<h2 className="([^"]+)"[^>]*>\{sessionLabel\}<\/h2>/)?.[1].split(/\s+/);
    expect(panelHeadingClasses).toContain("break-words");
    expect(panelHeadingClasses).not.toContain("truncate");
    expect(sessionPanel).not.toMatch(/<h2[^>]*title=\{sessionLabel\}/);
  });
});
