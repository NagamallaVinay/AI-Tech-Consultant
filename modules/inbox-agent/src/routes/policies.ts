/** Autonomy policy routes for Inbox Agent. */
import { FastifyPluginAsync } from "fastify";
import { z } from "zod";
import { getDatabase } from "../db.js";
import type { PolicyRow } from "../types.js";

const policyParamsSchema = z.object({
  category: z.string(),
});

export const policyRoutes: FastifyPluginAsync = async (app) => {
  const db = getDatabase();

  // List all policies
  app.get("/policies", async () => {
    const policies = db.prepare("SELECT * FROM autonomy_policies ORDER BY category").all() as PolicyRow[];
    return policies.map((p) => ({
      ...p,
      required_approvers: JSON.parse(p.required_approvers || "[]"),
    }));
  });

  // Get specific policy
  app.get("/policies/:category", async (request, reply) => {
    const { category } = policyParamsSchema.parse(request.params);
    const policy = db.prepare("SELECT * FROM autonomy_policies WHERE category = ?").get(category) as PolicyRow | undefined;

    if (!policy) {
      return reply.status(404).send({ error: "Policy not found" });
    }

    return { ...policy, required_approvers: JSON.parse(policy.required_approvers || "[]") };
  });

  // Update policy
  app.patch("/policies/:category", async (request, reply) => {
    const { category } = policyParamsSchema.parse(request.params);
    const schema = z.object({
      max_autonomy: z.enum(["none", "draft_only", "auto_send_low_risk"]).optional(),
      risk_threshold: z.number().min(0).max(1).optional(),
      required_approvers: z.array(z.string()).optional(),
    });

    const data = schema.parse(request.body);

    const existing = db.prepare("SELECT * FROM autonomy_policies WHERE category = ?").get(category) as PolicyRow | undefined;
    if (!existing) {
      return reply.status(404).send({ error: "Policy not found" });
    }

    const updates: string[] = [];
    const params: unknown[] = [];

    if (data.max_autonomy !== undefined) {
      updates.push("max_autonomy = ?");
      params.push(data.max_autonomy);
      // Reset counter when autonomy level changes
      if (data.max_autonomy !== existing.max_autonomy) {
        updates.push("consecutive_unchanged = 0");
      }
    }
    if (data.risk_threshold !== undefined) {
      updates.push("risk_threshold = ?");
      params.push(data.risk_threshold);
    }
    if (data.required_approvers !== undefined) {
      updates.push("required_approvers = ?");
      params.push(JSON.stringify(data.required_approvers));
    }

    updates.push("updated_at = CURRENT_TIMESTAMP");
    params.push(category);

    db.prepare(`UPDATE autonomy_policies SET ${updates.join(", ")} WHERE category = ?`).run(...params);

    return { category, status: "updated" };
  });

  // Revoke autonomy (emergency override)
  app.post("/policies/:category/revoke", async (request, reply) => {
    const { category } = policyParamsSchema.parse(request.params);
    const schema = z.object({ reason: z.string().optional() });
    const { reason } = schema.parse(request.body);

    const policy = db.prepare("SELECT * FROM autonomy_policies WHERE category = ?").get(category) as PolicyRow | undefined;
    if (!policy) {
      return reply.status(404).send({ error: "Policy not found" });
    }

    // Set to most restrictive
    db.prepare(`
      UPDATE autonomy_policies
      SET max_autonomy = 'none', consecutive_unchanged = 0, updated_at = CURRENT_TIMESTAMP
      WHERE category = ?
    `).run(category);

    app.log.warn({ category, reason }, "Autonomy revoked for category");

    return { category, status: "revoked", reason, previous_autonomy: policy.max_autonomy };
  });
};