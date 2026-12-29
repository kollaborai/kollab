import { describe, expect, it } from "vitest";
import { parseInvite } from "../../../../desktop/mobile/invite.js";

const NOW = 1_800_000_000;
const ID = "a".repeat(32);
const KEY = "b".repeat(64);

function invite(over = {}) {
  const params = {
    v: "1",
    id: ID,
    room: KEY,
    host: KEY,
    expires: String(NOW + 300),
    ...over,
  };
  return `https://kollabor.ai/relay/v1/phone/#${new URLSearchParams(params)}`;
}

describe("store app review invite parsing (#2642)", () => {
  it("accepts a marked invite with a far-future expiry and preserves its marker", () => {
    const url = invite({ review: "1", expires: "253402300799" });

    expect(parseInvite(url, NOW)).toEqual({
      url,
      directory: "https://kollabor.ai/relay/v1/phone/",
    });
  });

  it("rejects an ordinary invite with a far-future expiry", () => {
    expect(parseInvite(invite({ expires: "253402300799" }), NOW)).toBeNull();
  });

  it("rejects a review marker with any value other than 1", () => {
    expect(parseInvite(invite({ review: "true", expires: "253402300799" }), NOW)).toBeNull();
  });

  it("rejects an expired review invite", () => {
    expect(parseInvite(invite({ review: "1", expires: String(NOW) }), NOW)).toBeNull();
  });
});
