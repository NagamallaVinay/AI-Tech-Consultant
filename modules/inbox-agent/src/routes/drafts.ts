/** Draft routes for Inbox Agent. */
import { FastifyPluginAsync } from "fastify";
import { z } from "zod";
import { getDatabase } from "../db.js";
import { config } from "@shared/config.js";
import type { DraftRow, EmailRow, PolicyRow } from "../types.js";

const draftParamsSchema = z.object({
  id: z.string().uuid(),
});

const updateDraftSchema = z.object({
  body_text: z.string().min(1),
  body_html: z.string().optional(),
});

export const draftRoutes: FastifyPluginAsync = async (app) => {
  const db = getDatabase();

  // Get draft versions for an email
  app.get("/emails/:emailId/drafts", async (request) => {
    const { emailId } = z.object({ emailId: z.string().uuid() }).parse(request.params);
    const drafts = db.prepare(`
      SELECT * FROM drafts WHERE email_id = ? ORDER BY version DESC
    `).all(emailId) as DraftRow[];

    return drafts.map((d) => ({
      ...d,
      citations: JSON.parse(d.citations || "[]"),
    }));
  });

  // Get specific draft
  app.get("/drafts/:id", async (request, reply) => {
    const { id } = draftParamsSchema.parse(request.params);
    const draft = db.prepare("SELECT * FROM drafts WHERE id = ?").get(id) as DraftRow | undefined;

    if (!draft) {
      return reply.status(404).send({ error: "Draft not found" });
    }

    return { ...draft, citations: JSON.parse(draft.citations || "[]") };
  });

  // Update draft (human edit - creates new version)
  app.patch("/drafts/:id", async (request, reply) => {
    const { id } = draftParamsSchema.parse(request.params);
    const { body_text, body_html } = updateDraftSchema.parse(request.body);

    const currentDraft = db.prepare("SELECT * FROM drafts WHERE id = ?").get(id) as DraftRow | undefined;

    if (!currentDraft) {
      return reply.status(404).send({ error: "Draft not found" });
    }

    if (currentDraft.status !== "draft") {
      return reply.status(400).send({ error: "Can only edit drafts in 'draft' status" });
    }

    const newVersion = currentDraft.version + 1;
    const newDraftId = crypto.randomUUID();

    // Record feedback for learning
    db.prepare(`
      INSERT INTO feedback_learning (id, draft_id, original_draft, edited_draft, edit_type, pattern_tags)
      VALUES (?, ?, ?, ?, ?, ?)
    `).run(
      crypto.randomUUID(),
      id,
      currentDraft.body_text,
      body_text,
      "content",
      JSON.stringify(["human_edit"]),
    );

    // Create new version
    db.prepare(`
      INSERT INTO drafts (id, email_id, version, body_text, body_html, citations, status, created_at, updated_at)
      VALUES (?, ?, ?, ?, ?, ?, 'draft', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
    `).run(
      newDraftId,
      currentDraft.email_id,
      newVersion,
      body_text,
      body_html || null,
      currentDraft.citations,
    );

    // Reset autonomy counter for this category (human edited)
    const email = db.prepare("SELECT category FROM emails WHERE id = ?").get(currentDraft.email_id) as EmailRow | undefined;
    if (email?.category) {
      db.prepare(`
        UPDATE autonomy_policies SET consecutive_unchanged = 0, updated_at = CURRENT_TIMESTAMP WHERE category = ?
      `).run(email.category);
    }

    return { id: newDraftId, version: newVersion, body_text, status: "draft" };
  });

  // Approve and send draft
  app.post("/drafts/:id/approve", async (request, reply) => {
    const { id } = draftParamsSchema.parse(request.params);
    const { approved_by } = z.object({ approved_by: z.string().optional() }).parse(request.body);

    const draft = db.prepare("SELECT * FROM drafts WHERE id = ?").get(id) as DraftRow | undefined;

    if (!draft) {
      return reply.status(404).send({ error: "Draft not found" });
    }

    if (draft.status !== "draft") {
      return reply.status(400).send({ error: "Draft already processed" });
    }

    // Check autonomy policy
    const email = db.prepare("SELECT * FROM emails WHERE id = ?").get(draft.email_id) as EmailRow | undefined;
    if (!email) {
      return reply.status(404).send({ error: "Associated email not found" });
    }

    const policy = db.prepare("SELECT * FROM autonomy_policies WHERE category = ?").get(email.category) as PolicyRow | undefined;

    // If auto-send is enabled and confidence is high, allow without explicit approval
    const canAutoSend = policy && policy.max_autonomy === "auto_send_low_risk" &&
      (email.confidence || 0) >= (1 - policy.risk_threshold) &&
      policy.consecutive_unchanged >= config.IA_AUTONOMY_THRESHOLD;

    if (!approved_by && !canAutoSend) {
      return reply.status(400).send({
        error: "Approval required",
        message: "This draft requires human approval before sending",
        requires_approval: true,
      });
    }

    const approver = approved_by || "auto-send";

    // Update draft status
    db.prepare(`
      UPDATE drafts SET status = 'sent', approved_by = ?, approved_at = CURRENT_TIMESTAMP, sent_at = CURRENT_TIMESTAMP
      WHERE id = ?
    `).run(approver, id);

    // Simulate email delivery
    if (config.IA_SIMULATED_DELIVERY) {
      db.prepare(`
        INSERT INTO sent_emails_log (id, draft_id, to_address, subject, body_text)
        VALUES (?, ?, ?, ?, ?)
      `).run(crypto.randomUUID(), id, email.sender, `Re: ${email.subject}`, draft.body_text);
    }

    // Increment autonomy counter
    if (policy) {
      db.prepare(`
        UPDATE autonomy_policies SET consecutive_unchanged = consecutive_unchanged + 1, updated_at = CURRENT_TIMESTAMP
        WHERE category = ?
      `).run(email.category);
    }

    return { id, status: "sent", approved_by: approver, sent_at: new Date().toISOString() };
  });

  // Reject draft
  app.post("/drafts/:id/reject", async (request, reply) => {
    const { id } = draftParamsSchema.parse(request.params);
    const { reason } = z.object({ reason: z.string().optional() }).parse(request.body);

    const draft = db.prepare("SELECT * FROM drafts WHERE id = ?").get(id) as DraftRow | undefined;

    if (!draft) {
      return reply.status(404).send({ error: "Draft not found" });
    }

    db.prepare(`
      UPDATE drafts SET status = 'rejected', updated_at = CURRENT_TIMESTAMP WHERE id = ?
    `).run(id);

    // Reset autonomy counter on rejection
    const email = db.prepare("SELECT category FROM emails WHERE id = ?").get(draft.email_id) as EmailRow | undefined;
    if (email?.category) {
      db.prepare(`
        UPDATE autonomy_policies SET consecutive_unchanged = 0, updated_at = CURRENT_TIMESTAMP WHERE category = ?
      `).run(email.category);
    }

    return { id, status: "rejected", reason };
  });
};