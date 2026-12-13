/** Inbox Agent database initialization and connection. */
import Database from "better-sqlite3";
import { config } from "@shared/config.js";
import { mkdirSync } from "fs";
import { dirname } from "path";
import { fileURLToPath } from "url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

let db: Database.Database | null = null;

export function initDatabase(dbPath: string): Database.Database {
  if (db) return db;

  // Ensure directory exists
  mkdirSync(dirname(dbPath), { recursive: true });

  db = new Database(dbPath);
  db.pragma("journal_mode = WAL");
  db.pragma("synchronous = NORMAL");
  db.pragma("cache_size = -32768");
  db.pragma("temp_store = MEMORY");
  db.pragma("mmap_size = 268435456");

  // Email classifications
  db.exec(`
    CREATE TABLE IF NOT EXISTS emails (
      id TEXT PRIMARY KEY,
      message_id TEXT NOT NULL UNIQUE,
      thread_id TEXT,
      subject TEXT,
      sender TEXT,
      recipient TEXT,
      body_text TEXT,
      body_html TEXT,
      received_at TIMESTAMP,
      category TEXT,
      confidence REAL,
      reasoning TEXT,
      labels TEXT DEFAULT '[]',
      created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
  `);

  // Draft responses (versioned)
  db.exec(`
    CREATE TABLE IF NOT EXISTS drafts (
      id TEXT PRIMARY KEY,
      email_id TEXT NOT NULL REFERENCES emails(id) ON DELETE CASCADE,
      version INTEGER NOT NULL DEFAULT 1,
      body_text TEXT NOT NULL,
      body_html TEXT,
      citations TEXT DEFAULT '[]',
      status TEXT DEFAULT 'draft',
      approved_by TEXT,
      approved_at TIMESTAMP,
      sent_at TIMESTAMP,
      created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
      updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
      UNIQUE(email_id, version)
    )
  `);

  // Feedback learning
  db.exec(`
    CREATE TABLE IF NOT EXISTS feedback_learning (
      id TEXT PRIMARY KEY,
      draft_id TEXT NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
      original_draft TEXT NOT NULL,
      edited_draft TEXT NOT NULL,
      edit_type TEXT NOT NULL,
      pattern_tags TEXT DEFAULT '[]',
      created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
  `);

  // Autonomy policies
  db.exec(`
    CREATE TABLE IF NOT EXISTS autonomy_policies (
      category TEXT PRIMARY KEY,
      max_autonomy TEXT NOT NULL DEFAULT 'draft_only',
      risk_threshold REAL DEFAULT 0.7,
      required_approvers TEXT DEFAULT '[]',
      consecutive_unchanged INTEGER DEFAULT 0,
      updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
  `);

  // Simulated sent emails log
  db.exec(`
    CREATE TABLE IF NOT EXISTS sent_emails_log (
      id TEXT PRIMARY KEY,
      draft_id TEXT NOT NULL REFERENCES drafts(id),
      to_address TEXT NOT NULL,
      subject TEXT,
      body_text TEXT,
      sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
  `);

  // Indexes
  db.exec(`CREATE INDEX IF NOT EXISTS idx_emails_category ON emails(category)`);
  db.exec(`CREATE INDEX IF NOT EXISTS idx_emails_thread ON emails(thread_id)`);
  db.exec(`CREATE INDEX IF NOT EXISTS idx_drafts_email ON drafts(email_id)`);
  db.exec(`CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status)`);

  const connection = db;
  connection.transaction(() => {
    const migrate = (table: string, columns: Record<string, string>) => {
      const existing = connection.pragma("table_info(" + table + ")") as { name: string }[];
      for (const [column, type] of Object.entries(columns)) {
        if (!existing.some(row => row.name === column)) connection.exec("ALTER TABLE " + table + " ADD COLUMN " + column + " " + type);
      }
    };
    migrate("emails", { risk: "TEXT", classification: "TEXT", classification_id: "TEXT" });
    migrate("drafts", { origin: "TEXT", grounded: "INTEGER NOT NULL DEFAULT 0", prompt_version: "TEXT",
      classified_category: "TEXT", classification_id: "TEXT" });
    connection.exec(`CREATE TABLE IF NOT EXISTS inbox_metrics (
      id INTEGER PRIMARY KEY, operation TEXT NOT NULL, provider TEXT, model TEXT, prompt_version TEXT,
      outcome TEXT NOT NULL, latency_ms INTEGER NOT NULL, input_tokens INTEGER, output_tokens INTEGER,
      estimated_usd REAL, cached INTEGER, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )`);
    if (connection.pragma("user_version", { simple: true }) === 0) {
      connection.exec("UPDATE autonomy_policies SET consecutive_unchanged=0, max_autonomy=CASE WHEN max_autonomy='none' THEN 'none' ELSE 'draft_only' END");
      connection.pragma("user_version = 1");
    }
  }).immediate();

  // Initialize default policies
  const highRiskCategories = config.IA_HIGH_RISK_CATEGORIES.split(",").map(c => c.trim());
  for (const category of ["inquiry", "complaint", "request", "spam", "internal", "billing", "legal", "security", ...highRiskCategories]) {
    const isHighRisk = highRiskCategories.includes(category);
    db.prepare(`
      INSERT OR IGNORE INTO autonomy_policies (category, max_autonomy, risk_threshold, required_approvers)
      VALUES (?, ?, ?, ?)
    `).run(
      category,
      "draft_only",
      isHighRisk ? 0.5 : 0.7,
      JSON.stringify(isHighRisk ? ["manager", "legal"] : [])
    );
  }

  // Load 50 email fixtures if empty
  const count = db.prepare("SELECT COUNT(*) as c FROM emails").get() as { c: number };
  if (count.c === 0) {
    loadEmailFixtures(db);
  }

  return db;
}

export function closeDatabase(): void {
  db?.close();
  db = null;
}

export function getDatabase(): Database.Database {
  if (!db) {
    throw new Error("Database not initialized. Call initDatabase() first.");
  }
  return db;
}

function loadEmailFixtures(db: Database.Database): void {
  const fixtures = [
    // Inquiries
    { category: "inquiry", subject: "Question about API pricing", sender: "customer1@example.com", body: "Hi, I'd like to know more about your API pricing tiers. Could you send me the current rate card?" },
    { category: "inquiry", subject: "Integration documentation request", sender: "dev2@example.com", body: "Do you have updated integration docs for the new v2 API? The old ones seem outdated." },
    { category: "inquiry", subject: "Feature availability question", sender: "pm3@example.com", body: "Is the batch processing feature available in the starter plan or only enterprise?" },
    { category: "inquiry", subject: "SLA clarification needed", sender: "ops4@example.com", body: "Can you clarify the uptime SLA for the professional tier? We need 99.9% for compliance." },
    { category: "inquiry", subject: "Data residency requirements", sender: "legal5@example.com", body: "We need to know which regions your data centers are in for GDPR compliance." },
    { category: "inquiry", subject: "Rate limit increase request", sender: "eng6@example.com", body: "Our application needs higher rate limits. What's the process for requesting an increase?" },
    { category: "inquiry", subject: "Webhook reliability questions", sender: "dev7@example.com", body: "We're seeing intermittent webhook delivery failures. What's your retry policy?" },
    { category: "inquiry", subject: "SSO integration timeline", sender: "security8@example.com", body: "When will SAML/SSO integration be available? We need it for Q1 compliance audit." },
    { category: "inquiry", subject: "Export data format options", sender: "analyst9@example.com", body: "What export formats do you support for analytics data? We prefer Parquet." },
    { category: "inquiry", subject: "Mobile SDK roadmap", sender: "mobile10@example.com", body: "Any updates on the React Native SDK release? We're planning our mobile app." },

    // Requests
    { category: "request", subject: "Account deletion request", sender: "user11@example.com", body: "Please delete my account and all associated data per GDPR Article 17." },
    { category: "request", subject: "API key rotation needed", sender: "security12@example.com", body: "We need to rotate our production API keys. Can you guide us through the process?" },
    { category: "request", subject: "Plan upgrade request", sender: "billing13@example.com", body: "We'd like to upgrade from Professional to Enterprise tier effective next month." },
    { category: "request", subject: "Custom domain configuration", sender: "devops14@example.com", body: "Need help configuring custom domain for our tenant. DNS records are ready." },
    { category: "request", subject: "Webhook endpoint update", sender: "eng15@example.com", body: "Please update our webhook endpoint from old.example.com to new.example.com/webhooks" },
    { category: "request", subject: "Team member invitation", sender: "admin16@example.com", body: "Please add john.doe@company.com as a developer to our organization." },
    { category: "request", subject: "Invoice copy request", sender: "finance17@example.com", body: "Can you resend the November invoice? Our accounting system didn't capture it." },
    { category: "request", subject: "Data export for migration", sender: "migration18@example.com", body: "We're migrating to another provider. Need full data export in JSON format." },
    { category: "request", subject: "Permission level change", sender: "manager19@example.com", body: "Change jane.smith@company.com from viewer to editor access on Project Alpha." },
    { category: "request", subject: "API access for new service", sender: "platform20@example.com", body: "Need API credentials for our new microservice deployment in staging." },

    // Complaints
    { category: "complaint", subject: "Service outage impact", sender: "customer21@example.com", body: "Yesterday's 2-hour outage caused significant revenue loss. We need a post-mortem and credits." },
    { category: "complaint", subject: "Data loss incident", sender: "legal22@example.com", body: "We discovered missing records from last week. This is a serious compliance issue." },
    { category: "complaint", subject: "Billing discrepancy", sender: "finance23@example.com", body: "November invoice shows 40% increase without notification. Contract says 30-day notice required." },
    { category: "complaint", subject: "Support response time", sender: "ops24@example.com", body: "Critical P1 ticket open for 24 hours with no response. This violates our SLA." },
    { category: "complaint", subject: "API breaking changes", sender: "dev25@example.com", body: "You deployed breaking changes without versioning or notice. Our production is down." },

    // Internal
    { category: "internal", subject: "Weekly team sync notes", sender: "manager26@internal.com", body: "Notes from this week's team sync: API v2 on track, hiring 3 engineers, security audit next month." },
    { category: "internal", subject: "Security review findings", sender: "security27@internal.com", body: "Penetration test results: 2 medium findings in auth module, 1 low in logging. Remediation by Friday." },
    { category: "internal", subject: "Release candidate ready", sender: "release28@internal.com", body: "Version 2.4.0-rc1 is staged. Smoke tests passing. Schedule production deploy for Tuesday." },
    { category: "internal", subject: "Incident retrospective", sender: "sre29@internal.com", body: "Post-mortem for INC-2024-045: root cause was connection pool exhaustion. Fix deployed." },
    { category: "internal", subject: "Q1 planning document", sender: "pm30@internal.com", body: "Attached is the Q1 planning doc with OKRs, headcount, and major initiatives." },

    // Spam
    { category: "spam", subject: "Amazing investment opportunity!!!", sender: "spam1@example.com", body: "Guaranteed 500% returns in 30 days! Click here to invest now!" },
    { category: "spam", subject: "Your account will be closed", sender: "phish2@example.com", body: "Urgent: Verify your credentials immediately or lose access forever. Link: badsite.com" },
    { category: "spam", subject: "Free SEO audit for your website", sender: "marketing3@example.com", body: "We analyzed your site and found 50 critical errors. Buy our service to fix them." },
    { category: "spam", subject: "Nigerian prince needs help", sender: "scam4@example.com", body: "I am Prince Abubakar with $50M trapped. Send $5000 to help release funds." },
    { category: "spam", subject: "Congratulations! You won!", sender: "lottery5@example.com", body: "You've won $1,000,000! Just pay $100 processing fee to claim." },

    // More inquiries
    { category: "inquiry", subject: "Multi-region deployment", sender: "architect31@example.com", body: "Does your platform support active-active multi-region deployments?" },
    { category: "inquiry", subject: "Custom metrics dashboard", sender: "data32@example.com", body: "Can we build custom dashboards with our own calculated metrics?" },
    { category: "inquiry", subject: "Audit log retention", sender: "compliance33@example.com", body: "How long are audit logs retained? Can we export them to our SIEM?" },
    { category: "inquiry", subject: "GraphQL API support", sender: "frontend34@example.com", body: "Any plans for GraphQL API? Our frontend team prefers it over REST." },
    { category: "inquiry", subject: "Terraform provider status", sender: "iac35@example.com", body: "Is the Terraform provider officially supported? We manage everything as code." },

    // More requests
    { category: "request", subject: "Sandbox environment reset", sender: "qa36@example.com", body: "Please reset our sandbox environment to clean state for testing." },
    { category: "request", subject: "IP allowlist update", sender: "network37@example.com", body: "Add 203.0.113.0/24 to our IP allowlist for new office." },
    { category: "request", subject: "Custom webhook headers", sender: "integration38@example.com", body: "Need to add custom authentication headers to webhook deliveries." },
    { category: "request", subject: "Bulk user import", sender: "hr39@example.com", body: "Import 150 users from CSV. Template attached." },
    { category: "request", subject: "API usage report", sender: "analytics40@example.com", body: "Monthly API usage report for December, broken down by endpoint." },

    // More complaints
    { category: "complaint", subject: "Performance degradation", sender: "customer41@example.com", body: "API latency increased 3x since last deploy. P99 went from 200ms to 600ms." },
    { category: "complaint", subject: "Incorrect webhook payloads", sender: "dev42@example.com", body: "Webhooks sending malformed JSON since yesterday. Breaking our consumers." },
    { category: "complaint", subject: "Documentation errors", sender: "technical43@example.com", body: "Authentication docs have wrong endpoint. Wasted 4 hours debugging." },

    // More internal
    { category: "internal", subject: "Hiring pipeline update", sender: "recruiting44@internal.com", body: "3 offers extended, 2 accepted. Still need 2 senior backend engineers." },
    { category: "internal", subject: "Architecture decision log", sender: "architect45@internal.com", body: "ADR-047: Migrating from Redis to Dragonfly for caching layer." },

    // More spam
    { category: "spam", subject: "Cheap Viagra online", sender: "pharma6@example.com", body: "Best prices on generic medications. No prescription needed!" },
    { category: "spam", subject: "Work from home - earn $5000/week", sender: "scam7@example.com", body: "Easy data entry jobs. No experience required. Register now!" },
  ];

  const insert = db.prepare(`
    INSERT INTO emails (id, message_id, subject, sender, recipient, body_text, category, confidence, reasoning, labels, received_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
  `);

  for (let i = 0; i < fixtures.length; i++) {
    const f = fixtures[i];
    insert.run(
      crypto.randomUUID(),
      `<fixture-${i}@example.com>`,
      f.subject,
      f.sender,
      "support@company.com",
      f.body,
      f.category,
      0.95,
      `Fixture email for ${f.category} category`,
      JSON.stringify([f.category]),
    );
  }

  console.log(`Loaded ${fixtures.length} email fixtures`);
}