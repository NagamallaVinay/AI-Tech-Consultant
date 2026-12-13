import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const host = (key: string, defaultPort: number) =>
  "http://127.0.0.1:" + (process.env[key] || defaultPort);

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    host: "127.0.0.1",
    proxy: {
      "/api/kb": { target: host("KNOWLEDGE_BRAIN_PORT", 8001), changeOrigin: true, rewrite: (path) => path.replace(/^\/api\/kb/, "") },
      "/api/ia": { target: host("INBOX_AGENT_PORT", 8002), changeOrigin: true, rewrite: (path) => path.replace(/^\/api\/ia/, "") },
      "/api/mi": { target: host("MEETING_INTELLIGENCE_PORT", 8003), changeOrigin: true, rewrite: (path) => path.replace(/^\/api\/mi/, "") },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: true,
  },
});