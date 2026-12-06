import { createHash } from "node:crypto";
import sodium from "libsodium-wrappers";
import { expect, it } from "vitest";
import { AppRefused, verifyManifest } from "../src/phonelink/app-verify";

const sha = (bytes: Uint8Array) => createHash("sha256").update(bytes).digest("hex");
const protocol = "kollab-phonelink-app/1";

it("accepts a host-signed manifest with more than eight code chunks", async () => {
  await sodium.ready;
  const keys = sodium.crypto_sign_keypair();
  const host = sodium.to_hex(keys.publicKey);
  const files = Array.from({ length: 12 }, (_, index) => {
    const bytes = sodium.from_string(`chunk-${index}`);
    return { name: `CodeEditorView-${index}.js`, sha256: sha(bytes), size: bytes.length };
  });
  const serial = 100;
  const listing = `${serial}\n` + files.map((file) => `${file.name} ${file.sha256} ${file.size}`).join("\n");
  const bundle = sha(sodium.from_string(listing));
  const signature = sodium.to_hex(sodium.crypto_sign_detached(
    sodium.from_string(`${protocol}\n${host}\n${bundle}`), keys.privateKey,
  ));

  await expect(verifyManifest({ protocol, serial, files, bundle, host, signature }, host)).resolves.toMatchObject({ bundle });
  await expect(verifyManifest({ protocol, serial, files, bundle, host, signature }, "f".repeat(64))).rejects.toBeInstanceOf(AppRefused);
});
