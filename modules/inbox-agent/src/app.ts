import Fastify from "fastify";
import { timingSafeEqual } from "node:crypto";
import { ZodError } from "zod";
import { emailRoutes } from "./routes/emails.js";
import { draftRoutes } from "./routes/drafts.js";
import { feedbackRoutes } from "./routes/feedback.js";
import { policyRoutes } from "./routes/policies.js";
import { WorkflowError } from "./workflow.js";

export function buildApp(reviewToken = process.env.IA_REVIEW_TOKEN, logger = false) {
  const app = Fastify({ logger, bodyLimit: 32768 });
  app.addHook("onRequest", async (request, reply) => {
    if (!request.url.startsWith("/api/")) return;
    if (!/^(localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$/i.test(request.headers.host ?? "")) {
      return reply.code(403).send({ error: "Local Inbox access required" });
    }
    if (["GET", "HEAD"].includes(request.method)) return;
    if (request.headers["x-inbox-client"] !== "local") {
      return reply.code(403).send({ error: "Inbox client header required" });
    }
    const provided = request.headers["x-inbox-review-token"];
    if (!reviewToken || typeof provided !== "string" ||
        Buffer.byteLength(provided) !== Buffer.byteLength(reviewToken) ||
        !timingSafeEqual(Buffer.from(provided), Buffer.from(reviewToken))) {
      return reply.code(403).send({ error: "Reviewer token required" });
    }
  });
  app.setErrorHandler((error, request, reply) => {
    if (error instanceof WorkflowError) return reply.code(error.statusCode).send({ error: error.message });
    if (error instanceof ZodError) return reply.code(400).send({ error: "Invalid request" });
    if (error.statusCode && error.statusCode >= 400 && error.statusCode < 500) {
      return reply.code(error.statusCode).send({ error: "Invalid request" });
    }
    request.log.error("Inbox request failed");
    return reply.code(500).send({ error: "Internal server error" });
  });
  app.get("/health", async () => ({ status: "healthy", service: "inbox-agent" }));
  app.register(emailRoutes, { prefix: "/api/v1" });
  app.register(draftRoutes, { prefix: "/api/v1" });
  app.register(feedbackRoutes, { prefix: "/api/v1" });
  app.register(policyRoutes, { prefix: "/api/v1" });
  return app;
}
