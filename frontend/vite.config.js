import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 本地联调：`npm run dev` 起在 5173，/api 转发到本机 uvicorn（默认 12500，
// 与 backend/Dockerfile、docker-compose 的 api 端口一致；可用 VITE_API_TARGET 覆盖）。
export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": {
        target: process.env.VITE_API_TARGET || "http://127.0.0.1:12500",
        changeOrigin: true,
      },
    },
  },
});
