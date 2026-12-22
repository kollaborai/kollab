import { describe, expect, it } from "vitest";

import { retainOutputHistory } from "../src/components/terminal/use-terminal-ws-connection";

describe("terminal output history Unicode boundaries (#2255)", () => {
  it("does not split a surrogate pair when trimming an oversized frame", () => {
    const history: string[] = [];

    retainOutputHistory(history, "😀abc", 4);

    expect(history.join("")).toBe("abc");
  });
});
