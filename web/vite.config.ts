import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const API = "http://127.0.0.1:8000";
// The API accepts only its own local Host names, so the proxy presents the target's.
const toApi = { target: API, changeOrigin: true };

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5173, strictPort: true, proxy: { "/api": toApi, "/health": toApi } },
  test: { environment: "jsdom", restoreMocks: true, unstubGlobals: true, setupFiles: ["src/test/setup.ts"] },
});
