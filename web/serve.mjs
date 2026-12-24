// 某个环境的前端（scripts/env 启动）：WEB_PORT 本机端口，API_PORT 后端端口。
import { createServer } from "vite";
const { WEB_PORT, API_PORT } = process.env;
const s = await createServer({ configFile: "./vite.config.ts", cacheDir: `node_modules/.vite-${WEB_PORT}`,
  server: { port: Number(WEB_PORT), strictPort: true, proxy: { "/api": `http://127.0.0.1:${API_PORT}` } } });
await s.listen();
