// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { EmptyEditorState } from "./empty-editor-state";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const originalPlatform = Object.getOwnPropertyDescriptor(navigator, "platform");

function setPlatform(value: string) {
  Object.defineProperty(navigator, "platform", { configurable: true, get: () => value });
}

describe("EmptyEditorState shortcut line (#3387)", () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;

  beforeEach(() => {
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    if (originalPlatform) {
      Object.defineProperty(navigator, "platform", originalPlatform);
    }
  });

  it("hides the shortcut line for touch and uses ctrl off Mac", () => {
    setPlatform("Linux x86_64");
    act(() => {
      root.render(<EmptyEditorState showFilePicker onOpenFiles={() => {}} />);
    });

    const kbds = Array.from(host.querySelectorAll("kbd")).map((el) => el.textContent);
    expect(kbds).toEqual(["ctrl+p", "ctrl+\\"]);

    const line = host.querySelector("kbd")!.parentElement!;
    expect(line.className).toContain("pointer-coarse:hidden");
    expect(
      Array.from(host.querySelectorAll("button")).some((b) => b.textContent === "Browse files"),
    ).toBe(true);

    setPlatform("MacIntel");
    act(() => {
      root.render(<EmptyEditorState showFilePicker onOpenFiles={() => {}} />);
    });
    const macKbds = Array.from(host.querySelectorAll("kbd")).map((el) => el.textContent);
    expect(macKbds).toEqual(["cmd+p", "cmd+\\"]);
  });
});
