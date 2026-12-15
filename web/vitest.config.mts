import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: {
    // Mirror the "@/*" alias from tsconfig.json so tests import the same way app code does.
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    environment: "node",
    include: ["tests/**/*.test.{ts,tsx}"],
    // Most tests are plain logic and run in Node. Component tests opt into a
    // browser-like DOM with a `// @vitest-environment jsdom` comment at the top.
  },
});
