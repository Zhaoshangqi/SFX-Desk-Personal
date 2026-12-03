import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  build: {
    rolldownOptions: {
      input: {
        main: "index.html",
        quickSearch: "quick-search.html",
      },
    },
  },
  clearScreen: false,
  server: {
    host: "127.0.0.1",
    port: 5177,
    strictPort: true,
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    css: true,
  },
});
