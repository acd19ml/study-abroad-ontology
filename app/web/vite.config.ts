import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 开发时 /api 转给本地语义服务（app/agent/server.py，默认 8765）
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
});
