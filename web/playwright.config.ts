import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "tests",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  use: { baseURL: "http://localhost:5191", trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { viewport: { width: 1360, height: 850 } } },
    { name: "phone", use: { viewport: { width: 390, height: 844 }, hasTouch: true } },
  ],
  // The finished app, exactly as visitors get it. The tests answer for the API.
  webServer: {
    command: "npm run build && npx vite preview",
    port: 5191,
    reuseExistingServer: false,
  },
});
