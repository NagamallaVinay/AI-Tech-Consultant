/** Email routes for Inbox Agent. */
import { FastifyPluginAsync } from "fastify";
import { z } from "zod";
import { getDatabase } from "../db.js";
import { knowledgeBrainApi, SearchResult } from "@shared/api-client.js";
import type { EmailRow, EmailWithParsedLabels } from "../types.js";

const emailListQuerySchema = z.object({
  page: z.coerce.number().int().positive().default(1),
  limit: z.coerce.number().int().positive().max(100).default(20),
  category: z.string().optional(),
  status: z.string().optional(),
});

const classifyParamsSchema = z.object({
  id: z.string().uuid(),
});

export const emailRoutes: FastifyPluginAsync = async (app) => {
  const db = getDatabase();

  // List emails
  app.get("/emails", async (request) => {
    const query = emailListQuerySchema.parse(request.query);
    const offset = (query.page - 1) * query.limit;

    let whereClause = "WHERE 1=1";
    const params: unknown[] = [];

    if (query.category) {
      whereClause += " AND category = ?";
      params.push(query.category);
    }
    if (query.status) {
      whereClause += " AND status = ?";
      params.push(query.status);
    }

    const total = db.prepare(`SELECT COUNT(*) as c FROM emails ${whereClause}`).get(...params) as { c: number };
    const emails = db.prepare(`
      SELECT * FROM emails ${whereClause} ORDER BY created_at DESC LIMIT ? OFFSET ?
    `).all(...params, query.limit, offset) as EmailRow[];

    return {
      emails: emails.map((e): EmailWithParsedLabels => ({
        ...e,
        labels: JSON.parse(e.labels || "[]"),
      })),
      pagination: {
        page: query.page,
        limit: query.limit,
        total: total.c,
        pages: Math.ceil(total.c / query.limit),
      },
    };
  });

  // Get single email
  app.get("/emails/:id", async (request, reply) => {
    const { id } = classifyParamsSchema.parse(request.params);
    const email = db.prepare("SELECT * FROM emails WHERE id = ?").get(id) as EmailRow | undefined;

    if (!email) {
      return reply.status(404).send({ error: "Email not found" });
    }

    return { ...email, labels: JSON.parse(email.labels || "[]") } as EmailWithParsedLabels;
  });

  // Classify email
  app.post("/emails/:id/classify", async (request, reply) => {
    const { id } = classifyParamsSchema.parse(request.params);
    const email = db.prepare("SELECT * FROM emails WHERE id = ?").get(id) as EmailRow | undefined;

    if (!email) {
      return reply.status(404).send({ error: "Email not found" });
    }

    // Simple rule-based classification (placeholder for LLM classifier)
    const text = `${email.subject} ${email.body_text}`.toLowerCase();

    let category = "inquiry";
    let confidence = 0.7;
    let reasoning = "Default classification";

    if (text.includes("complaint") || text.includes("issue") || text.includes("problem") || text.includes("angry")) {
      category = "complaint";
      confidence = 0.9;
      reasoning = "Complaint keywords detected";
    } else if (text.includes("request") || text.includes("please") || text.includes("need") || text.includes("add") || text.includes("update")) {
      category = "request";
      confidence = 0.85;
      reasoning = "Request keywords detected";
    } else if (text.includes("spam") || text.includes("free") || text.includes("win") || text.includes("guaranteed")) {
      category = "spam";
      confidence = 0.95;
      reasoning = "Spam keywords detected";
    } else if (email.sender.includes("@internal.com")) {
      category = "internal";
      confidence = 0.99;
      reasoning = "Internal sender domain";
    } else {
      category = "inquiry";
      confidence = 0.8;
      reasoning = "General inquiry patterns";
    }

    db.prepare(`
      UPDATE emails SET category = ?, confidence = ?, reasoning = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?
    `).run(category, confidence, reasoning, id);

    return { id, category, confidence, reasoning };
  });

  // Generate draft for email
  app.post("/emails/:id/draft", async (request, reply) => {
    const { id } = classifyParamsSchema.parse(request.params);
    const email = db.prepare("SELECT * FROM emails WHERE id = ?").get(id) as EmailRow | undefined;

    if (!email) {
      return reply.status(404).send({ error: "Email not found" });
    }

    if (!email.category) {
      return reply.status(400).send({ error: "Email must be classified first" });
    }

    // Search knowledge base for relevant context
    let searchResults: SearchResult[] = [];
    try {
      const searchResponse = await knowledgeBrainApi.search(
        `${email.subject} ${email.body_text}`,
        5
      );
      searchResults = searchResponse.results;
    } catch (error) {
      app.log.warn({ err: error }, "Knowledge Brain search failed");
    }

    // Build draft using template (placeholder for LLM drafter)
    const citations = searchResults.map((r, i) => ({
      chunk_id: r.chunk_id,
      doc_title: r.citation.title,
      snippet: r.content.slice(0, 200),
    }));

    const draftBody = buildDraftTemplate(email, searchResults);

    const draftId = crypto.randomUUID();
    const version = 1;

    db.prepare(`
      INSERT INTO drafts (id, email_id, version, body_text, citations, status)
      VALUES (?, ?, ?, ?, ?, 'draft')
    `).run(draftId, id, version, draftBody, JSON.stringify(citations));

    return {
      id: draftId,
      email_id: id,
      version,
      body_text: draftBody,
      citations,
      status: "draft",
    };
  });

  function buildDraftTemplate(email: EmailRow, searchResults: SearchResult[]): string {
    const greetings: Record<string, string> = {
      inquiry: "Thank you for your inquiry.",
      complaint: "I apologize for the inconvenience you've experienced.",
      request: "Thank you for your request.",
      internal: "Thanks for the update.",
      spam: "",
    };

    const greeting = greetings[email.category || "inquiry"] || "Thank you for your message.";

    let body = `${greeting}\n\n`;

    if (email.category === "inquiry") {
      body += "I've looked into your question and here's what I found:\n\n";
      if (searchResults.length > 0) {
        body += "Based on our knowledge base:\n";
        for (const result of searchResults.slice(0, 3)) {
          body += `- ${result.content.slice(0, 300)}...\n`;
        }
        body += "\n";
      } else {
        body += "I'm researching this and will get back to you with a detailed answer soon.\n\n";
      }
      body += "Is there anything specific you'd like me to elaborate on?";
    } else if (email.category === "complaint") {
      body += "We take this seriously and are investigating the issue. ";
      body += "A team member will follow up with you within 24 hours with an update.\n\n";
      body += "In the meantime, is there anything urgent we can help with?";
    } else if (email.category === "request") {
      body += "I've received your request and will process it. ";
      body += "You'll receive a confirmation once it's complete.\n\n";
      body += "If you need to make any changes, please let me know.";
    } else if (email.category === "internal") {
      body += "Noted. Thank you for sharing this update.";
    } else {
      body += "If this is a legitimate inquiry, please resend with more details.";
    }

    body += "\n\nBest regards,\nSupport Team";

    return body;
  }
};