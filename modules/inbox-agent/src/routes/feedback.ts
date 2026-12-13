import type { FastifyPluginAsync } from "fastify";
import { z } from "zod";
import { getDatabase } from "../db.js";
import { promptRevision } from "../agent.js";
import { getDraft, recordFeedback, threshold, WorkflowError } from "../workflow.js";
import type { FeedbackRow, PolicyRow } from "../types.js";

export const feedbackRoutes: FastifyPluginAsync = async (app) => {
  const db = getDatabase();

  app.post("/feedback", async (request) => {
    const data = z.object({
      draft_id: z.string().uuid(),
      original_draft: z.string().max(12000).optional(),
      edited_draft: z.string().trim().min(1).max(12000),
      edit_type: z.enum(["tone", "fact", "structure", "citation", "content"]),
      pattern_tags: z.array(z.string().max(100)).max(8).default([]),
    }).strict().parse(request.body);
    return db.transaction(() => {
      const draft = getDraft(data.draft_id);
      if (draft.status !== "sent") throw new WorkflowError(409, "Use the draft review workflow before delivery");
      if (draft.body_text === data.edited_draft) throw new WorkflowError(400, "Provide a substantive correction");
      const id = recordFeedback(draft, data.edited_draft, data.edit_type, data.pattern_tags);
      return { id, status: "recorded" };
    }).immediate();
  });

  app.get("/learning/stats", async () => {
    const { c: total_feedbacks } = db.prepare("SELECT COUNT(*) AS c FROM feedback_learning").get() as { c: number };
    const policies = db.prepare("SELECT * FROM autonomy_policies ORDER BY category").all() as PolicyRow[];
    return {
      total_feedbacks,
      by_edit_type: db.prepare("SELECT edit_type,COUNT(*) AS count FROM feedback_learning GROUP BY edit_type").all(),
      by_pattern: db.prepare("SELECT pattern_tags,COUNT(*) AS count FROM feedback_learning GROUP BY pattern_tags").all(),
      autonomy_status: policies.map(policy => ({
        category: policy.category, max_autonomy: policy.max_autonomy,
        consecutive_unchanged: policy.consecutive_unchanged, threshold,
        eligible: policy.max_autonomy === "auto_send_low_risk" && policy.consecutive_unchanged >= threshold,
        prompt_version: promptRevision(policy.category).id,
      })),
    };
  });

  app.get("/summary", async () => db.prepare(`SELECT
    (SELECT COUNT(*) FROM emails) AS emails,
    (SELECT COUNT(*) FROM drafts d WHERE status='draft' AND NOT EXISTS
       (SELECT 1 FROM drafts newer WHERE newer.email_id=d.email_id AND newer.version>d.version)) AS pending_approvals,
    (SELECT COUNT(*) FROM sent_emails_log) AS simulated_replies,
    (SELECT COALESCE(SUM(input_tokens + output_tokens),0) FROM inbox_metrics) AS model_tokens,
    (SELECT SUM(estimated_usd) FROM inbox_metrics) AS estimated_model_usd`).get());

  app.get("/metrics", async () => ({
    feedback: db.prepare("SELECT edit_type,COUNT(*) AS samples FROM feedback_learning GROUP BY edit_type").all(),
    operations: db.prepare(`SELECT operation,provider,model,prompt_version,outcome,COUNT(*) AS samples,
      AVG(latency_ms) AS mean_latency_ms,MAX(latency_ms) AS max_latency_ms,SUM(input_tokens) AS input_tokens,
      SUM(output_tokens) AS output_tokens,SUM(estimated_usd) AS estimated_usd,SUM(cached) AS cache_hits
      FROM inbox_metrics GROUP BY operation,provider,model,prompt_version,outcome`).all(),
    quality: db.prepare(`SELECT origin,classified_category,prompt_version,grounded,COUNT(*) AS versions,
      SUM(status='sent' AND approved_by IS NOT NULL) AS human_sent,
      SUM(status='sent' AND approved_by IS NULL AND origin='generated') AS auto_sent,
      SUM(status='rejected') AS rejected,SUM(status='superseded') AS superseded
      FROM drafts GROUP BY origin,classified_category,prompt_version,grounded`).all(),
  }));

  app.get("/drafts/:id/feedback", async (request) => {
    const { id } = z.object({ id: z.string().uuid() }).parse(request.params);
    getDraft(id);
    return (db.prepare("SELECT * FROM feedback_learning WHERE draft_id=? ORDER BY rowid DESC").all(id) as FeedbackRow[])
      .map(row => ({ ...row, pattern_tags: JSON.parse(row.pattern_tags || "[]") as string[] }));
  });
};
