import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { MENU_CARDS } from "../src/components/shell/MenuHoverCard";
import { useIsMobile } from "../src/hooks/use-mobile";

describe("shell look (#1942)", () => {
  it("registers explanatory cards for what the microphone does", () => {
    expect(MENU_CARDS.voiceMute.description).toMatch(/hears you/i);
    expect(MENU_CARDS.voiceUnmute.description).toMatch(/cannot hear you/i);
    expect(MENU_CARDS.voiceOff.description).toMatch(/keep typing/i);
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
