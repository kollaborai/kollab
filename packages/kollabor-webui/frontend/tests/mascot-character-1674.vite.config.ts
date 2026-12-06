import { resolve } from "node:path";
import { defineConfig } from "vite";

const frontendRoot = resolve(import.meta.dirname, "..");
const repoRoot = resolve(frontendRoot, "../../..");

export default defineConfig({
  root: frontendRoot,
  resolve: { alias: { "@": resolve(frontendRoot, "src") } },
  server: { host: "127.0.0.1", port: 4174, strictPort: true, fs: { allow: [repoRoot] } },
});
