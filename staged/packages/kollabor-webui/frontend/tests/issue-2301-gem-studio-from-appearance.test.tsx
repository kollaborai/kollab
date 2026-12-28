import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AgentAppearance } from "@/components/gems/GemStudio";

const agents = [{ name: "sapphire" }] as Parameters<typeof AgentAppearance>[0]["agents"];
const focus = { gem: "sapphire", where: "/work/alpha", folder: "/work/alpha" };

describe("Gem Studio opens from Agent Settings > Appearance #2301", () => {
  it("offers Open Gem Studio when the shell can open it", () => {
    const html = renderToStaticMarkup(<AgentAppearance agents={agents} focus={focus} onDone={() => {}} onOpenStudio={() => {}} />);
    expect(html).toContain("Open Gem Studio");
  });

  it("leaves the button out when nothing can open the studio", () => {
    const html = renderToStaticMarkup(<AgentAppearance agents={agents} focus={focus} onDone={() => {}} />);
    expect(html).not.toContain("Open Gem Studio");
  });
});
