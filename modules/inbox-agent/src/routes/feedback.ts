/** Feedback learning routes for Inbox Agent. */
import { FastifyPluginAsync } from "fastify";
import { z } from "zod";
import { getDatabase } from "../db.js";
import type { FeedbackRow, PolicyRow } from "../types.js";

const feedbackParamsSchema = z.object({
  id: z.string().uuid(),
});

export const feedbackRoutes: FastifyPluginAsync = async (app) => {
  const db = getDatabase();

  // Submit feedback on a sent draft (for learning)
  app.post("/feedback", async (request) => {
    const schema = z.object({
      draft_id: z.string().uuid(),
      original_draft: z.string(),
      edited_draft: z.string(),
      edit_type: z.enum(["tone", "fact", "structure", "citation", "content"]),
      pattern_tags: z.array(z.string()).optional(),
    });

    const data = schema.parse(request.body);

    const feedbackId = crypto.randomUUID();

    db.prepare(`
      INSERT INTO feedback_learning (id, draft_id, original_draft, edited_draft, edit_type, pattern_tags)
      VALUES (?, ?, ?, ?, ?, ?)
    `).run(
      feedbackId,
      data.draft_id,
      data.original_draft,
      data.edited_draft,
      data.edit_type,
      JSON.stringify(data.pattern_tags || []),
    );

    return { id: feedbackId, status: "recorded" };
  });

  // Get learning statistics
  app.get("/learning/stats", async () => {
    const totalFeedbacks = db.prepare("SELECT COUNT(*) as c FROM feedback_learning").get() as { c: number };
    const byType = db.prepare(`
      SELECT edit_type, COUNT(*) as count FROM feedback_learning GROUP BY edit_type
    `).all();
    const byPattern = db.prepare(`
      SELECT pattern_tags, COUNT(*) as count FROM feedback_learning GROUP BY pattern_tags
    `).all();

    // Autonomy eligibility per category
    const policies = db.prepare("SELECT * FROM autonomy_policies").all() as PolicyRow[];
    const autonomyStatus = policies.map((p) => ({
      category: p.category,
      max_autonomy: p.max_autonomy,
      consecutive_unchanged: p.consecutive_unchanged,
      threshold: 20,
      eligible: p.consecutive_unchanged >= 20 && p.max_autonomy === "auto_send_low_risk",
    }));

    return {
      total_feedbacks: totalFeedbacks.c,
      by_edit_type: byType,
      by_pattern: byPattern,
      autonomy_status: autonomyStatus,
    };
  });

  // Get feedback history for a draft
  app.get("/drafts/:id/feedback", async (request, reply) => {
    const { id } = feedbackParamsSchema.parse(request.params);
    const feedback = db.prepare(`
      SELECT * FROM feedback_learning WHERE draft_id = ? ORDER BY created_at DESC
    `).all(id) as FeedbackRow[];

    return feedback.map((f) => ({
      ...f,
      pattern_tags: JSON.parse(f.pattern_tags || "[]"),
    }));
  });
};