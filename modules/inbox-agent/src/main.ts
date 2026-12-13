/** Inbox Agent Fastify application. */
import Fastify from "fastify";
import cors from "@fastify/cors";
import sensible from "@fastify/sensible";
import pino from "pino";

import { config } from "@shared/config.js";
import { initDatabase } from "./db.js";
import { emailRoutes } from "./routes/emails.js";
import { draftRoutes } from "./routes/drafts.js";
import { feedbackRoutes } from "./routes/feedback.js";
import { policyRoutes } from "./routes/policies.js";

// Create pino logger instance - pino is CommonJS, use default import
const pinoLogger = (pino as any)({
  level: config.LOG_LEVEL,
  transport: config.APP_ENV === "development" ? { target: "pino-pretty" } : undefined,
});

async function main() {
  // Initialize database
  initDatabase(config.INBOX_AGENT_DB_PATH);

  const app = Fastify({
    logger: pinoLogger,
    ajv: { customOptions: { strict: false } },
  });

  // Plugins
  await app.register(cors, { origin: true });
  await app.register(sensible);

  // Request ID hook
  app.addHook("onRequest", async (request) => {
    const reqId = request.headers["x-request-id"];
    request.id = Array.isArray(reqId) ? reqId[0] : (reqId || crypto.randomUUID().slice(0, 8));
  });

  // Health endpoint
  app.get("/health", async () => ({
    status: "healthy",
    service: "inbox-agent",
    version: "0.1.0",
    port: config.INBOX_AGENT_PORT,
  }));

  // API routes
  await app.register(emailRoutes, { prefix: "/api/v1" });
  await app.register(draftRoutes, { prefix: "/api/v1" });
  await app.register(feedbackRoutes, { prefix: "/api/v1" });
  await app.register(policyRoutes, { prefix: "/api/v1" });

  // Error handler
  app.setErrorHandler((error, request, reply) => {
    request.log.error({ err: error }, "Unhandled error");
    reply.status(500).send({ error: "Internal server error", request_id: request.id });
  });

  try {
    await app.listen({ port: config.INBOX_AGENT_PORT, host: "127.0.0.1" });
    pinoLogger.info(`Inbox Agent started on port ${config.INBOX_AGENT_PORT}`);
  } catch (err) {
    pinoLogger.error(err);
    process.exit(1);
  }
}

main();