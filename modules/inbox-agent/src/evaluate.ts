import { readFileSync } from "node:fs";
import { z } from "zod";
import { classify, classificationSchema } from "./agent.js";
import { closeDatabase, initDatabase } from "./db.js";

const caseSchema = z.object({
  id: z.string(), subject: z.string(), body_text: z.string(),
  expected: classificationSchema.pick({ category: true, risk: true }),
});
const cases = readFileSync(new URL("../../../data/eval_cases/inbox-phase4.jsonl", import.meta.url), "utf8")
  .trim().split(/\r?\n/).map(line => caseSchema.parse(JSON.parse(line)));
const requested = [...new Set(process.argv.slice(2))];
if (!requested.length || requested.length > 3 || requested.some(id => !cases.some(item => item.id === id))) {
  throw new Error("Supply 1–3 case IDs from inbox-phase4.jsonl. Each case compares Gemini and NVIDIA.");
}

const db = initDatabase(":memory:");
try {
  for (const item of cases.filter(row => requested.includes(row.id))) {
    for (const provider of ["gemini", "nvidia"] as const) {
      const start = performance.now();
      const before = db.prepare("SELECT MAX(id) AS id FROM inbox_metrics").get() as { id: number | null };
      try {
        const { category, risk } = await classify(item, provider);
        console.log(JSON.stringify({ id: item.id, provider, category, risk, expected: item.expected,
          exact_match: category === item.expected.category && risk === item.expected.risk,
          ...usage(before.id), latency_ms: Math.round(performance.now() - start) }));
      } catch {
        console.log(JSON.stringify({ id: item.id, provider, outcome: "failed", ...usage(before.id),
          latency_ms: Math.round(performance.now() - start) }));
        process.exitCode = 1;
      }
    }
  }
} finally {
  closeDatabase();
}

function usage(previous: number | null) {
  return db.prepare(`SELECT outcome,input_tokens,output_tokens,estimated_usd,cached FROM inbox_metrics
    WHERE id>? ORDER BY id DESC LIMIT 1`).get(previous ?? 0) ?? { outcome: "local_guard" };
}
