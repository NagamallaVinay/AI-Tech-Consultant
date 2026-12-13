/** TypeScript types for Inbox Agent database rows. */
export interface EmailRow {
  id: string;
  message_id: string;
  thread_id: string | null;
  subject: string;
  sender: string;
  recipient: string;
  body_text: string;
  body_html: string | null;
  received_at: string | null;
  category: string | null;
  confidence: number | null;
  reasoning: string | null;
  risk: "low" | "medium" | "high" | null;
  classification: string | null;
  classification_id: string | null;
  labels: string;
  created_at: string;
}

export interface DraftRow {
  id: string;
  email_id: string;
  version: number;
  body_text: string;
  body_html: string | null;
  citations: string;
  status: string;
  approved_by: string | null;
  origin: "generated" | "edited" | "manual" | null;
  grounded: number;
  prompt_version: string | null;
  classified_category: string | null;
  classification_id: string | null;
  approved_at: string | null;
  sent_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface FeedbackRow {
  id: string;
  draft_id: string;
  original_draft: string;
  edited_draft: string;
  edit_type: string;
  pattern_tags: string;
  created_at: string;
}

export interface PolicyRow {
  category: string;
  max_autonomy: string;
  risk_threshold: number;
  required_approvers: string;
  consecutive_unchanged: number;
  updated_at: string;
}

export interface SentEmailRow {
  id: string;
  draft_id: string;
  to_address: string;
  subject: string | null;
  body_text: string;
  sent_at: string;
}

export interface EmailWithParsedLabels extends Omit<EmailRow, "labels"> {
  labels: string[];
}

export interface DraftWithParsedCitations extends Omit<DraftRow, "citations"> {
  citations: { chunk_id: string; doc_title: string; snippet: string }[];
}

export interface PolicyWithParsedApprovers extends Omit<PolicyRow, "required_approvers"> {
  required_approvers: string[];
}

export interface FeedbackWithParsedTags extends Omit<FeedbackRow, "pattern_tags"> {
  pattern_tags: string[];
}