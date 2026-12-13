/** Held-out replay. Identical simulated model choices isolate the effect of local feedback checks. */
import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { ground, promptRevision, type Classification } from "./agent.js";
import { closeDatabase, initDatabase } from "./db.js";
import { getEmail, recordFeedback, storeDraft } from "./workflow.js";

type TestCase = { id: string; query: string; evidence: string; expected_terms: string[] };
const cases: TestCase[] = readFileSync(new URL("../../../data/eval_cases/phase7-task-holdout.jsonl", import.meta.url), "utf8")
  .trim().split(/\r?\n/).slice(0, 20).map(line => JSON.parse(line));
const db = initDatabase(":memory:");
const realFetch = globalThis.fetch;
const measures = [];
let current = cases[0];
let good = true;

globalThis.fetch = async (url) => {
  const sentence = good ? current.evidence : "The standard support dashboard provides more information about general administration.";
  if (String(url).endsWith("/search")) {
    return Response.json({ query: current.query, search_mode: "hybrid", latency_ms: 0, results: [{
      chunk_id: randomUUID(), document_id: randomUUID(), content: sentence, score: 1,
      citation: { title: "Synthetic support excerpt", source_uri: "https://support.brilliantdirectories.com/synthetic-replay", locator: "Text" },
    }] });
  }
  return Response.json({ content: JSON.stringify({ source: 0, quote: sentence }), model: "synthetic-replay",
    provider: "gemini", input_tokens: 0, output_tokens: 0, estimated_usd: null, cached: false });
};

try {
  const baseline = promptRevision("inquiry");
  const id = randomUUID();
  db.prepare("INSERT INTO emails (id,message_id,subject,sender,body_text,category) VALUES (?,?,?,?,?,'inquiry')")
    .run(id, id, "Synthetic feedback seed", "sender@example.invalid", "How can I configure a testing feature?");
  const draft = storeDraft(getEmail(id), "General product information.", { origin: "generated" });
  recordFeedback(draft, "Answer with evidence about the specific feature.", "fact");
  const revised = promptRevision("inquiry");
  for (const variant of [baseline, revised]) {
    let correctDrafts = 0;
    let unsupportedDrafts = 0;
    let abstentions = 0;
    for (const [index, item] of cases.entries()) {
      current = item;
      good = index % 2 === 0;
      const classification: Classification = { category: "inquiry", risk: "low", confidence: .95, flags: [],
        reasoning: "Synthetic replay", lookup_query: item.expected_terms.join(" ") };
      const result = await ground(classification, variant);
      if (!result.grounded) abstentions++;
      else if (good && item.expected_terms.every(term => result.body.toLowerCase().includes(term))) correctDrafts++;
      else unsupportedDrafts++;
    }
    measures.push({ prompt_version: variant.id, cases: cases.length, correct_drafts: correctDrafts,
      unsupported_drafts: unsupportedDrafts, abstentions });
  }
  console.log(JSON.stringify({ protocol: "fixed synthetic model outputs; local feedback-policy ablation", measures }, null, 2));
} finally {
  globalThis.fetch = realFetch;
  closeDatabase();
}
