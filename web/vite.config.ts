import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 开发时把 /api 转给后端（uvicorn 默认 8000）
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  test: { environment: "jsdom", globals: true, setupFiles: ["src/test-setup.ts"] },
} as never);
