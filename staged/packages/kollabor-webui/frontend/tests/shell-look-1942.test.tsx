import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { MENU_CARDS } from "../src/components/shell/MenuHoverCard";
import { useIsMobile } from "../src/hooks/use-mobile";

describe("shell look (#1942)", () => {
  it("registers explanatory cards for both microphone states", () => {
    expect(MENU_CARDS.voiceStart.title).toBe("Start Voice");
    expect(MENU_CARDS.voiceStart.description).toMatch(/microphone/i);
    expect(MENU_CARDS.voiceStop.title).toBe("Stop Listening");
    expect(MENU_CARDS.voiceStop.description).toMatch(/voice off/i);
  });

  it("uses the matchMedia mobile state on its first render", () => {
    vi.stubGlobal("window", {
      matchMedia: (query: string) => ({ matches: query === "(max-width: 767px)" }),
    });
    function Probe() {
      return <span>{String(useIsMobile())}</span>;
    }

    expect(renderToStaticMarkup(<Probe />)).toBe("<span>true</span>");
    vi.unstubAllGlobals();
  });
});
