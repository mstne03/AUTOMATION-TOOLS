import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  globalTeardown: "./e2e/global-teardown.ts",
  timeout: 60_000,
  // Capturas pixel perfect (SEO-139): ni un píxel distinto. `threshold` solo absorbe el redondeo de la
  // GPU (1/255 por canal en bordes, medido en la máquina de Marc); el 0.2 de serie dejaba pasar
  // cambios de color, y con un 0,2 % de píxeles cabía una entrada entera de la barra lateral.
  expect: { timeout: 10_000, toHaveScreenshot: { maxDiffPixels: 0, threshold: 0.01 } },
  snapshotPathTemplate: "{testDir}/__capturas__/{arg}{ext}",
  fullyParallel: false,
  workers: 1, // el sidecar admite un turno de chat a la vez y comparte estado
  reporter: "list",
  use: {
    baseURL: "http://localhost:1420",
    viewport: { width: 1200, height: 800 },
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
});
