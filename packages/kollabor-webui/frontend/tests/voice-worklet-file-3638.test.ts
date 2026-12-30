// Settings > Voice records in the web UI too, whose page policy refuses blob: and data: scripts. So the sound worklet is
// a file there. The page that PhoneLink serves has no files beside it, and carries the worklet itself (#3638).
import path from "node:path";
import { build, type Rolldown } from "vite";
import { expect, it } from "vitest";

const root = path.resolve(__dirname, "..");

async function built(mode: string) {
  const [{ output }] = [(await build({
    root, mode, logLevel: "silent",
    build: { write: false, rollupOptions: { input: "src/voice/phone-audio.ts", preserveEntrySignatures: "strict" } },
  })) as Rolldown.RolldownOutput | Rolldown.RolldownOutput[]].flat();
  return {
    files: output.filter(({ type, fileName }) => type === "asset" && fileName.includes("worklet")).map(({ fileName }) => fileName),
    code: output.map((one) => (one.type === "chunk" ? one.code : "")).join(""),
  };
}

it("the web UI has the worklet as a file", async () => {
  const { files, code } = await built("production");
  expect(files).toEqual([expect.stringMatching(/phone-audio-worklet-.+\.js$/)]);
  expect(code).toContain(path.basename(files[0]));
  expect(code).not.toContain("data:text/javascript");
});

it("the phone page has it inside", async () => {
  const { files, code } = await built("phone-app");
  expect(files).toEqual([]);
  expect(code).toContain("registerProcessor");
  expect(code).not.toContain("data:text/javascript");
});
