import type { FastifyPluginAsync } from "fastify";
import { z } from "zod";
import { getDatabase } from "../db.js";
import { getDraft, getEmail, latestDraft, pendingDraft, recordFeedback, sendDraft, serializeDraft, storeDraft } from "../workflow.js";

const idSchema = z.object({ id: z.string().uuid() });
const bodySchema = z.string().trim().min(1).max(12000);
const reviewer = z.string().trim().min(1).max(100);

export const draftRoutes: FastifyPluginAsync = async (app) => {
  const db = getDatabase();

  app.get("/emails/:id/drafts", async (request) => {
    const { id } = idSchema.parse(request.params);
    getEmail(id);
    return (db.prepare("SELECT id FROM drafts WHERE email_id=? ORDER BY version DESC").all(id) as {id: string}[])
      .map(row => serializeDraft(getDraft(row.id)));
  });

  app.get("/drafts/:id", async (request) => serializeDraft(getDraft(idSchema.parse(request.params).id)));

  app.patch("/drafts/:id", async (request) => {
    const { id } = idSchema.parse(request.params);
    const { body_text } = z.object({ body_text: bodySchema }).strict().parse(request.body);
    return db.transaction(() => {
      const draft = pendingDraft(id);
      if (body_text === draft.body_text) return serializeDraft(draft);
      recordFeedback(draft, body_text, "content", ["human_edit"]);
      return serializeDraft(storeDraft(getEmail(draft.email_id), body_text, { origin: "edited", prompt: draft.prompt_version ?? undefined }));
    }).immediate();
  });

  app.post("/drafts/:id/approve", async (request) => {
    const { id } = idSchema.parse(request.params);
    const { approved_by } = z.object({ approved_by: reviewer }).strict().parse(request.body);
    return db.transaction(() => serializeDraft(sendDraft(pendingDraft(id), approved_by))).immediate();
  });

  app.post("/drafts/:id/reject", async (request) => {
    const { id } = idSchema.parse(request.params);
    const { reason } = z.object({ reason: z.string().trim().max(500).default("") }).strict().parse(request.body ?? {});
    return db.transaction(() => {
      const draft = pendingDraft(id);
      recordFeedback(draft, "", "rejection", reason ? [reason] : []);
      db.prepare("UPDATE drafts SET status='rejected',updated_at=CURRENT_TIMESTAMP WHERE id=?").run(id);
      return serializeDraft(getDraft(id));
    }).immediate();
  });

  app.post("/emails/:id/manual-reply", async (request) => {
    const { id } = idSchema.parse(request.params);
    const { body_text, approved_by } = z.object({ body_text: bodySchema, approved_by: reviewer }).strict().parse(request.body);
    return db.transaction(() => {
      const email = getEmail(id);
      const previous = latestDraft(id);
      const draft = storeDraft(email, body_text, { origin: "manual" });
      recordFeedback(previous ?? draft, body_text, "manual");
      return serializeDraft(sendDraft(draft, approved_by));
    }).immediate();
  });
};
