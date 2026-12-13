/** TypeScript configuration using zod with process.env. */
import { z } from "zod";

const envSchema = z.object({
  APP_ENV: z.enum(["development", "production", "test"]).default("development"),
  LOG_LEVEL: z.enum(["debug", "info", "warn", "error"]).default("info"),
  INBOX_AGENT_PORT: z.coerce.number().default(8002),
  INBOX_AGENT_DB_PATH: z.string().default("data/inbox_agent.db"),
  KNOWLEDGE_BRAIN_URL: z.string().url().default("http://localhost:8001"),
  DEFAULT_LLM_PROVIDER: z.enum(["nvidia", "openai", "anthropic", "gemini", "ollama"]).default("anthropic"),
  IA_AUTONOMY_THRESHOLD: z.coerce.number().default(20),
  IA_RISK_THRESHOLD: z.coerce.number().default(0.7),
  IA_HIGH_RISK_CATEGORIES: z.string().default("complaint,legal,security,billing"),
  IA_SIMULATED_DELIVERY: z.coerce.boolean().default(true),
});

export const config = envSchema.parse(process.env);

export type Config = z.infer<typeof envSchema>;