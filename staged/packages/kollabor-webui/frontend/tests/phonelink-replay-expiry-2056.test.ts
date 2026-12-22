import { describe, expect, it } from "vitest";
import sodium from "libsodium-wrappers";
import { PhoneTransport } from "../src/phonelink/phone-transport";

const HOST = "a".repeat(64);

describe("PhoneLink inbound replay expiry (#2056)", () => {
  it("prunes expired IDs while retaining live IDs after an authenticated frame", async () => {
    await sodium.ready;
    const now = Math.floor(Date.now() / 1000);
    const expiredId = "1".repeat(32);
    const liveId = "2".repeat(32);
    const frameId = "3".repeat(32);
    const transport = new PhoneTransport(
      { host: HOST, id: "b".repeat(32), approved: true } as never,
      () => {},
    );
    const internal = transport as unknown as {
      hostSession: string;
      session: string;
      key: string;
      roomHash: string;
      hostBox: Uint8Array;
      seen: Map<string, number>;
      seenByExpiry: Map<number, Set<string>>;
      receive: (frame: never) => void;
    };
    internal.hostSession = "c".repeat(32);
    internal.session = "d".repeat(32);
    internal.key = "e".repeat(64);
    internal.roomHash = "f".repeat(64);
    internal.hostBox = new Uint8Array(sodium.crypto_box_BEFORENMBYTES);
    internal.seen.set(expiredId, now - 1);
    internal.seenByExpiry.set(now - 1, new Set([expiredId]));
    internal.seen.set(liveId, now + 30);
    internal.seenByExpiry.set(now + 30, new Set([liveId]));

    const body = {
      v: 1,
      from: HOST,
      to: internal.key,
      from_session: internal.hostSession,
      to_session: internal.session,
      room: internal.roomHash,
      id: frameId,
      sent_at: now,
      expires_at: now + 60,
      kind: "response",
      payload: { reply_to: "4".repeat(32), method: "phone_http", result: {} },
    };
    const nonce = new Uint8Array(sodium.crypto_box_NONCEBYTES);
    const encrypted = sodium.crypto_box_easy_afternm(
      sodium.from_string(JSON.stringify(body)),
      nonce,
      internal.hostBox,
    );
    const ciphertext = sodium.to_base64(
      new Uint8Array([...nonce, ...encrypted]),
      sodium.base64_variants.ORIGINAL,
    );

    try {
      internal.receive({
        from: HOST,
        session: internal.hostSession,
        id: frameId,
        ciphertext,
      } as never);

      expect(internal.seen.has(expiredId)).toBe(false);
      expect(internal.seenByExpiry.has(now - 1)).toBe(false);
      expect(internal.seen.get(liveId)).toBe(now + 30);
      expect(internal.seen.get(frameId)).toBe(now + 60);
      expect(internal.seenByExpiry.get(now + 30)).toEqual(new Set([liveId]));
      expect(internal.seenByExpiry.get(now + 60)).toEqual(new Set([frameId]));
    } finally {
      transport.close();
    }
  });
});
