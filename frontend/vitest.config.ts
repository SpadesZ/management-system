// File Path: frontend/vitest.config.ts
// Timestamp: 2026-12-11T00:00:00+08:00
// Version: v0.1

import { defineConfig } from "vitest/config";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  plugins: [vue()],
  test: {
    environment: "jsdom",
    include: ["tests/**/*.spec.ts"],
    css: false,
    server: {
      deps: {
        inline: ["element-plus"],
      },
    },
  },
});
