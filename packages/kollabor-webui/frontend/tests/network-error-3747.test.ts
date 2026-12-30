import { describe, expect, it, vi } from "vitest";
import { ApiError, EngineApi, errorText } from "../src/api";

describe("unanswered requests", () => {
  it.each(["Failed to fetch", "Load failed", "NetworkError when attempting to fetch resource."])(
    "explains a browser network failure: %s",
    (message) => {
      expect(errorText(new TypeError(message))).toBe("Kollab is not answering. Try again in a moment.");
    },
  );

  it("preserves an engine response without its status prefix", () => {
    expect(errorText(new ApiError("403: access denied", 403, {}))).toBe("Access denied");
  });

  it("keeps other errors and empty or non-ASCII messages", () => {
    expect(errorText(new Error("already running"))).toBe("Already running");
    expect(errorText(new TypeError("Requested device not found"))).toBe("Requested device not found");
    expect(errorText("")).toBe("");
    expect(errorText(new ApiError("409: échec", 409, {}))).toBe("Échec");
  });

  it("preserves request-construction TypeErrors from fetch", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn()
        .mockRejectedValueOnce(new TypeError("config unavailable"))
        .mockRejectedValueOnce(new TypeError("Request with GET/HEAD method cannot have body.")),
    );

    try {
      await expect(
        new EngineApi("http://engine.test").request("/sessions", {
          method: "GET",
          body: "{}",
        }),
      ).rejects.toMatchObject({ message: "Request with GET/HEAD method cannot have body." });
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
