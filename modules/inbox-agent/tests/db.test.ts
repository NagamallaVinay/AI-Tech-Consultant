// Tests for Inbox Agent database.
import { describe, it, expect, beforeEach, afterEach } from "vitest";
import { closeDatabase, initDatabase, getDatabase } from "../src/db.js";
import { config } from "@shared/config.js";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "path";

describe("Inbox Agent Database", () => {
  let testDir: string;
  let testDbPath: string;

  beforeEach(() => {
    testDir = mkdtempSync(join(tmpdir(), "inbox-agent-test-"));
    testDbPath = join(testDir, "inbox.db");
  });

  afterEach(() => {
    closeDatabase();
    rmSync(testDir, { recursive: true, force: true });
  });

  it("should initialize database with all tables", () => {
    const db = initDatabase(testDbPath);

    const tables = db.prepare("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").all() as { name: string }[];
    const tableNames = tables.map(t => t.name);

    expect(tableNames).toContain("emails");
    expect(tableNames).toContain("drafts");
    expect(tableNames).toContain("feedback_learning");
    expect(tableNames).toContain("autonomy_policies");
    expect(tableNames).toContain("sent_emails_log");
  });

  it("should load 52 email fixtures", () => {
    initDatabase(testDbPath);
    const db = getDatabase();

    const count = db.prepare("SELECT COUNT(*) as c FROM emails").get() as { c: number };
    expect(count.c).toBe(52);
  });

  it("should have emails in all 5 categories", () => {
    initDatabase(testDbPath);
    const db = getDatabase();

    const categories = db.prepare("SELECT DISTINCT category FROM emails WHERE category IS NOT NULL").all() as { category: string }[];
    const categoryNames = categories.map(c => c.category).sort();

    expect(categoryNames).toEqual(["complaint", "inquiry", "internal", "request", "spam"]);
  });

  it("should have autonomy policies for all categories", () => {
    initDatabase(testDbPath);
    const db = getDatabase();

    const policies = db.prepare("SELECT * FROM autonomy_policies").all() as any[];
    expect(policies.length).toBeGreaterThanOrEqual(5); // At least 5 base categories

    const highRiskCats = config.IA_HIGH_RISK_CATEGORIES.split(",").map(c => c.trim());
    for (const cat of highRiskCats) {
      const policy = policies.find(p => p.category === cat);
      expect(policy).toBeDefined();
      if (policy) {
        expect(policy.risk_threshold).toBe(0.5);
      }
    }
  });

  it("should create and retrieve drafts with versions", () => {
    initDatabase(testDbPath);
    const db = getDatabase();

    // Get an email
    const email = db.prepare("SELECT id FROM emails LIMIT 1").get() as { id: string };

    // Create draft v1
    const draftId1 = crypto.randomUUID();
    db.prepare(`
      INSERT INTO drafts (id, email_id, version, body_text, citations, status)
      VALUES (?, ?, ?, ?, ?, ?)
    `).run(draftId1, email.id, 1, "First draft", "[]", "draft");

    // Create draft v2 (edit)
    const draftId2 = crypto.randomUUID();
    db.prepare(`
      INSERT INTO drafts (id, email_id, version, body_text, citations, status)
      VALUES (?, ?, ?, ?, ?, ?)
    `).run(draftId2, email.id, 2, "Second draft", "[]", "draft");

    const drafts = db.prepare("SELECT * FROM drafts WHERE email_id = ? ORDER BY version").all(email.id) as any[];
    expect(drafts.length).toBe(2);
    expect(drafts[0].version).toBe(1);
    expect(drafts[1].version).toBe(2);
    expect(drafts[0].body_text).toBe("First draft");
    expect(drafts[1].body_text).toBe("Second draft");
  });

  it("should enforce unique email_id + version constraint", () => {
    initDatabase(testDbPath);
    const db = getDatabase();

    // Get the second email to avoid conflict with previous test
    const email = db.prepare("SELECT id FROM emails LIMIT 1 OFFSET 1").get() as { id: string };

    db.prepare(`
      INSERT INTO drafts (id, email_id, version, body_text, status)
      VALUES (?, ?, ?, ?, ?)
    `).run(crypto.randomUUID(), email.id, 1, "Draft v1", "draft");

    // Second insert with same email_id and version should fail
    expect(() => {
      db.prepare(`
        INSERT INTO drafts (id, email_id, version, body_text, status)
        VALUES (?, ?, ?, ?, ?)
      `).run(crypto.randomUUID(), email.id, 1, "Draft v1 duplicate", "draft");
    }).toThrow();
  });

  it("should track feedback learning", () => {
    initDatabase(testDbPath);
    const db = getDatabase();

    // Get a different email ID (not the first one used in other tests)
    const email = db.prepare("SELECT id FROM emails LIMIT 1 OFFSET 2").get() as { id: string };

    const draftId = crypto.randomUUID();
    db.prepare(`
      INSERT INTO drafts (id, email_id, version, body_text, status)
      VALUES (?, ?, ?, ?, ?)
    `).run(draftId, email.id, 1, "Original", "draft");

    db.prepare(`
      INSERT INTO feedback_learning (id, draft_id, original_draft, edited_draft, edit_type, pattern_tags)
      VALUES (?, ?, ?, ?, ?, ?)
    `).run(crypto.randomUUID(), draftId, "Original", "Edited", "tone", '["human_edit"]');

    const feedback = db.prepare("SELECT * FROM feedback_learning WHERE draft_id = ?").all(draftId) as any[];
    expect(feedback.length).toBe(1);
    expect(feedback[0].edit_type).toBe("tone");
    expect(JSON.parse(feedback[0].pattern_tags)).toContain("human_edit");
  });
});