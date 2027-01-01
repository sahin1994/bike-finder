import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  build: { chunkSizeWarningLimit: 1200 }, // the map library is big, and the map is the app
  server: {
    port: 5190,
    strictPort: true,
    // While you develop, the API comes from the running pipeline (`make up`)
    proxy: { "/api": "http://127.0.0.1:8065" },
  },
  preview: { port: 5191, strictPort: true },
  test: { include: ["src/**/*.test.ts"] },
});
