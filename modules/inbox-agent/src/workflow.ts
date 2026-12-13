import { randomUUID } from "node:crypto";
import { getDatabase } from "./db.js";
import { highRiskCategories, promptRevision } from "./agent.js";
import type { DraftRow, EmailRow, PolicyRow } from "./types.js";

export const threshold = 20;

export class WorkflowError extends Error {
  constructor(readonly statusCode: number, message: string) { super(message); }
}

export function getEmail(id: string) {
  const email = getDatabase().prepare("SELECT * FROM emails WHERE id=?").get(id) as EmailRow | undefined;
  if (!email) throw new WorkflowError(404, "Email not found");
  return email;
}

export function latestDraft(id: string) {
  return getDatabase().prepare("SELECT * FROM drafts WHERE email_id=? ORDER BY version DESC LIMIT 1")
    .get(id) as DraftRow | undefined;
}

export function getDraft(id: string) {
  const draft = getDatabase().prepare("SELECT * FROM drafts WHERE id=?").get(id) as DraftRow | undefined;
  if (!draft) throw new WorkflowError(404, "Draft not found");
  return draft;
}

export function pendingDraft(id: string) {
  const draft = getDraft(id);
  if (draft.status !== "draft" || latestDraft(draft.email_id)?.id !== id) {
    throw new WorkflowError(409, "Only the current pending draft can be reviewed");
  }
  return draft;
}

export function serializeDraft(draft: DraftRow) {
  return { ...draft, citations: JSON.parse(draft.citations || "[]") as unknown[], simulated: true };
}

export function storeDraft(email: EmailRow, body: string, opts: {
  origin: "generated" | "edited" | "manual"; grounded?: boolean; citations?: unknown[]; prompt?: string;
}) {
  const db = getDatabase();
  const previous = latestDraft(email.id);
  if (db.prepare("SELECT 1 FROM drafts WHERE email_id=? AND status='sent'").get(email.id)) {
    throw new WorkflowError(409, "A reply was already sent");
  }
  if (previous?.status === "draft") db.prepare("UPDATE drafts SET status='superseded' WHERE id=?").run(previous.id);
  const id = randomUUID();
  db.prepare(`INSERT INTO drafts (id,email_id,version,body_text,citations,status,origin,grounded,prompt_version,
    classified_category,classification_id) VALUES (?,?,?,?,?,'draft',?,?,?,?,?)`)
    .run(id, email.id, (previous?.version ?? 0) + 1, body, JSON.stringify(opts.citations ?? []),
      opts.origin, Number(opts.grounded ?? false), opts.prompt ?? null, email.category, email.classification_id);
  return getDraft(id);
}

export function qualityDrop(category: string | null) {
  if (category) getDatabase().prepare(`UPDATE autonomy_policies SET consecutive_unchanged=0,
    max_autonomy=CASE WHEN max_autonomy='none' THEN 'none' ELSE 'draft_only' END,
    updated_at=CURRENT_TIMESTAMP WHERE category=?`).run(category);
}

export function recordFeedback(draft: DraftRow, edited: string, type: string, tags: string[] = []) {
  const id = randomUUID();
  getDatabase().prepare(`INSERT INTO feedback_learning (id,draft_id,original_draft,edited_draft,edit_type,pattern_tags)
    VALUES (?,?,?,?,?,?)`).run(id, draft.id, draft.body_text, edited, type, JSON.stringify(tags));
  qualityDrop(draft.classified_category ?? getEmail(draft.email_id).category);
  return id;
}

export function sendDraft(draft: DraftRow, reviewer: string | null) {
  const db = getDatabase();
  const email = getEmail(draft.email_id);
  const policy = db.prepare("SELECT * FROM autonomy_policies WHERE category=?").get(email.category) as PolicyRow | undefined;
  const eligible = Boolean(policy && email.category && !highRiskCategories.has(email.category) &&
    email.risk === "low" && (email.confidence ?? 0) >= Math.max(0.9, 1 - policy.risk_threshold) &&
    draft.origin === "generated" && draft.grounded && draft.classification_id &&
    draft.classification_id === email.classification_id && draft.prompt_version === promptRevision(email.category).id);
  if (!reviewer && (!eligible || policy?.max_autonomy !== "auto_send_low_risk" ||
      policy.consecutive_unchanged < threshold)) return draft;

  pendingDraft(draft.id);
  if (db.prepare("SELECT 1 FROM drafts WHERE email_id=? AND status='sent'").get(email.id)) {
    throw new WorkflowError(409, "A reply was already sent");
  }
  db.prepare(`INSERT INTO sent_emails_log (id,draft_id,to_address,subject,body_text)
    VALUES (?,?,?,?,?)`).run(randomUUID(), draft.id, email.sender, "Re: " + (email.subject ?? ""), draft.body_text);
  db.prepare(`UPDATE drafts SET status='sent',approved_by=?,
    approved_at=CASE WHEN ? IS NULL THEN NULL ELSE CURRENT_TIMESTAMP END,sent_at=CURRENT_TIMESTAMP WHERE id=?`)
    .run(reviewer, reviewer, draft.id);
  if (reviewer && eligible && policy?.max_autonomy !== "none") {
    db.prepare(`UPDATE autonomy_policies SET consecutive_unchanged=consecutive_unchanged+1,
      max_autonomy=CASE WHEN consecutive_unchanged+1>=? THEN 'auto_send_low_risk' ELSE 'draft_only' END,
      updated_at=CURRENT_TIMESTAMP WHERE category=?`).run(threshold, email.category);
  } else if (reviewer && !eligible) {
    qualityDrop(email.category);
  }
  return getDraft(draft.id);
}
