import { defineConfig, devices } from "@playwright/test";
import { existsSync, mkdtempSync } from "node:fs";
import { resolve } from "node:path";
import { tmpdir } from "node:os";

const root = resolve(process.cwd(), "..");
const localPython = resolve(root, ".venv/Scripts/python.exe");
const python = existsSync(localPython) ? '"' + localPython + '"' : "python";
const runData = mkdtempSync(resolve(tmpdir(), "ai-consultant-e2e-"));
const env = {
  ...process.env as Record<string, string>,
  KNOWLEDGE_BRAIN_PORT: "18101", KNOWLEDGE_BRAIN_URL: "http://127.0.0.1:18101", INBOX_AGENT_PORT: "18102", MEETING_INTELLIGENCE_PORT: "18103", DASHBOARD_PORT: "18104",
  KNOWLEDGE_BRAIN_DB_PATH: resolve(runData, "knowledge.db"), INBOX_AGENT_DB_PATH: ":memory:",
  MEETING_INTELLIGENCE_DB_PATH: resolve(runData, "meeting.db"),
  KB_EXPERT_REVIEW_TOKEN: "synthetic-expert-token-for-e2e",
  IA_REVIEW_TOKEN: "synthetic-inbox-token-for-e2e",
  MI_REVIEW_TOKEN: "synthetic-meeting-token-for-e2e",
  GEMINI_MAX_REQUESTS_PER_RUN: "0", NVIDIA_MAX_REQUESTS_PER_RUN: "0", ANTHROPIC_MAX_REQUESTS_PER_RUN: "0", HF_HUB_OFFLINE: "1", TRANSFORMERS_OFFLINE: "1",
};
export default defineConfig({
  testDir: "./e2e",
  outputDir: resolve(root, "data/embedding_cache/dashboard-e2e"),
  fullyParallel: false,
  workers: 1,
  timeout: 50000,
  reporter: "list",
  use: { baseURL: "http://127.0.0.1:18104", channel: "msedge", screenshot: "only-on-failure" },
  projects: [{ name: "edge", use: { ...devices["Desktop Edge"], viewport: { width: 1440, height: 960 } } }],
  webServer: [
    { command: python + " e2e/service.py kb", env, url: "http://127.0.0.1:18101/health", timeout: 60000 },
    { command: "node --import tsx src/main.ts", cwd: resolve(root, "modules/inbox-agent"), env, url: "http://127.0.0.1:18102/health" },
    { command: python + " e2e/service.py mi", env, url: "http://127.0.0.1:18103/health", timeout: 60000 },
    { command: "node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 18104 --strictPort", env, url: "http://127.0.0.1:18104" },
  ],
});
