import type { FastifyPluginAsync } from "fastify";
import { z } from "zod";
import { randomUUID } from "node:crypto";
import { getDatabase } from "../db.js";
import { categories, classificationSchema, classify, ground, promptRevision } from "../agent.js";
import { getEmail, latestDraft, qualityDrop, sendDraft, serializeDraft, storeDraft, WorkflowError } from "../workflow.js";
import type { EmailRow } from "../types.js";

const idSchema = z.object({ id: z.string().uuid() });
const querySchema = z.object({
  page: z.coerce.number().int().positive().max(100000).default(1),
  limit: z.coerce.number().int().positive().max(100).default(20),
  category: z.enum(categories).optional(),
  status: z.enum(["pending", "sent"]).optional(),
});
const serialize = (email: EmailRow) => ({ ...email, labels: JSON.parse(email.labels || "[]") as string[] });

export const emailRoutes: FastifyPluginAsync = async (app) => {
  const db = getDatabase();
  const inFlight = new Set<string>();

  async function oneAtATime<T>(id: string, operation: () => Promise<T>) {
    if (inFlight.has(id)) throw new WorkflowError(409, "An Inbox operation is already running");
    inFlight.add(id);
    try { return await operation(); } finally { inFlight.delete(id); }
  }

  app.get("/emails", async (request) => {
    const { category, status, page, limit } = querySchema.parse(request.query);
    const where = `WHERE (? IS NULL OR category=?) AND (? IS NULL OR
      CASE WHEN EXISTS (SELECT 1 FROM drafts WHERE email_id=emails.id AND drafts.status='sent')
        THEN 'sent' ELSE 'pending' END=?)`;
    const args = [category ?? null, category ?? null, status ?? null, status ?? null];
    const { c: total } = db.prepare("SELECT COUNT(*) AS c FROM emails " + where).get(...args) as { c: number };
    const emails = db.prepare("SELECT * FROM emails " + where + " ORDER BY created_at DESC,id LIMIT ? OFFSET ?")
      .all(...args, limit, (page - 1) * limit) as EmailRow[];
    return { emails: emails.map(serialize), pagination: { page, limit, total, pages: Math.ceil(total / limit) } };
  });

  app.get("/emails/:id", async (request) => serialize(getEmail(idSchema.parse(request.params).id)));

  app.post("/emails/:id/classify", async (request) => {
    const { id } = idSchema.parse(request.params);
    return oneAtATime(id, async () => {
      const email = getEmail(id);
      if (email.classification_id) {
        return { id, ...classificationSchema.parse(JSON.parse(email.classification ?? "{}")) };
      }
      const previous = latestDraft(id);
      if (previous?.status === "sent") throw new WorkflowError(409, "A reply was already sent");
      let result;
      try { result = await classify(email); }
      catch { throw new WorkflowError(503, "Classification unavailable. Manual review is available."); }
      return db.transaction(() => {
        if (latestDraft(id)?.id !== previous?.id) throw new WorkflowError(409, "Review state changed");
        db.prepare(`UPDATE emails SET category=?,confidence=?,reasoning=?,risk=?,classification=?,classification_id=? WHERE id=?`)
          .run(result.category, result.confidence, result.reasoning, result.risk, JSON.stringify(result), randomUUID(), id);
        return { id, ...result };
      }).immediate();
    });
  });

  app.post("/emails/:id/draft", async (request) => {
    const { id } = idSchema.parse(request.params);
    return oneAtATime(id, async () => {
      const email = getEmail(id);
      if (!email.classification_id) throw new WorkflowError(409, "Classify the email first");
      const previous = latestDraft(id);
      if (previous?.status === "draft") return serializeDraft(previous);
      if (previous?.status === "sent") return serializeDraft(previous);
      const classification = classificationSchema.parse(JSON.parse(email.classification ?? "{}"));
      if (classification.category === "spam") throw new WorkflowError(409, "Spam requires manual review");
      const revision = promptRevision(classification.category);
      let result;
      try { result = await ground(classification, revision); }
      catch {
        qualityDrop(classification.category);
        throw new WorkflowError(503, "Grounding unavailable. Manual review is available.");
      }
      return db.transaction(() => {
        if (latestDraft(id)?.id !== previous?.id) throw new WorkflowError(409, "Review state changed");
        if (!result.grounded && classification.risk === "low") qualityDrop(classification.category);
        const draft = storeDraft(email, result.body, {
          origin: "generated", grounded: result.grounded, citations: result.citations, prompt: revision.id,
        });
        return serializeDraft(sendDraft(draft, null));
      }).immediate();
    });
  });
};
