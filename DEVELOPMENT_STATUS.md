# Development Status Report

## Knowledge Brain free-trial incident

**Date** 2026-12-14 (IST)

- The manual setup question took 49,105 ms and was queued as `unsupported_or_unverified`. That outcome combines explicit model abstention with rejected evidence, and the old backend did not retain the model reply or the specific validation result. The definition question took 4,270 ms and displayed `provider_unavailable`. The old backend handled local limits, upstream HTTP errors, transport failures and empty generations with that same reason. Available logs did not retain the upstream status or finish reason for that request. The dashboard also labeled provider failures as insufficient evidence, which obscured the distinction.
- The active database held 1,712 documents, 2,777 chunks and 2,777 embeddings. The completed [Free Trial Period article](https://support.brilliantdirectories.com/support/solutions/articles/12000046572-free-trial-period) had three chunks. The article's first chunk passed the evidence filter for both questions and contained the full setup procedure within the prompt window. It ranked second behind the folder summary for both questions. The respective hybrid scores were 0.6637 and 0.5931 for the article and 0.6663 and 0.6026 for the folder. The original service's warm search API took 159 and 147 ms client-side. SQLite used the NumPy vector fallback.
- The application used Gemini 3.5 Flash-Lite for live text. Both verification requests completed. The answer route previously requested a 384-token output budget.
- Fixed a reproduced validation defect that discarded earlier exact quotes when several steps came from one chunk. Every excerpt still requires an exact match against its supplied passage before publication. The prompt requests excerpts directly, allows up to five, and uses a 768-token output limit inside the existing application cap. Gemini text completions require a normal finish, and the backend now records safe HTTP status, finish reason, token counts, and answer phase timings. The dashboard distinguishes provider unavailability from an unverified answer.
- Cached embedding startup had been rechecking the remote model repository. A controlled constructor comparison took 306 ms from cache and 6,276 ms with the old remote lookup enabled. The loader now checks local model files first and retains download on a cache miss. The historical 49,105 ms request had no phase timings, so its exact breakdown remains unknown.
- Verified both questions over HTTP on a fresh instance of the actual FastAPI application using an isolated SQLite backup of the active index. Startup to readiness took 29,059 ms. The pre-existing service was left running. The verification instance made exactly two Gemini inference requests within the existing allowance. Both Gemini responses returned HTTP 200 with `STOP` and zero thought tokens. Billing settings and provider selection stayed as configured.

| Question | Verified answer summary | Citation | Retrieval / provider / API / client |
|---|---|---|---|
| How can I configure a free trial period for a membership plan in Brilliant Directories? | Open **Finance → Membership Plans**, edit the plan, and select **Sign Ups & Upgrades**. Set **Enable Free Trial Period** to **Yes** for New Signups, Plan Changes, or both. Enter the **Number of Free Trial Days** and save. The API returned all four steps as exact excerpts. | [Free Trial Period](https://support.brilliantdirectories.com/support/solutions/articles/12000046572-free-trial-period), chunk 0, score 0.6637 | 4,853 / 1,221 / 6,088 / 6,101 ms |
| What is the Free Trial Period in Brilliant Directories? | The add-on lets administrators offer a specified number of free days on individual paid membership plans. The API returned the article's definition as an exact excerpt. | [Free Trial Period](https://support.brilliantdirectories.com/support/solutions/articles/12000046572-free-trial-period), chunk 0, score 0.5931 | 2,198 / 838 / 3,113 / 3,120 ms |

- All 108 Python tests passed, including new regressions for multiple verified excerpts from one chunk and rejection of truncated Gemini text. The dashboard passed TypeScript checking with output disabled.

## Phase 8-A Documentation and submission preparation

**Date** 2026-12-14 (IST)

- Finalized README, DESIGN, EVALS and AI_LOG. Prepared the dashboard demonstration, meeting walkthrough and evidence checklist.
- Preserved the interrupted session's setup and verification fixes. Its isolated checkout setup log reports completion. This session launched the stack using `.\scripts\start.ps1 -NoBrowser -PassThru` on isolated ports with fresh SQLite paths and hosted request limits set to zero. All three direct API health checks, all three dashboard-proxied health checks and the dashboard root returned **HTTP 200**.
- The first regression attempt reported **105 passed, one failed**. The mocked vision test inherited the hosted Gemini cap and skipped its fake attempt. After giving that fixture an explicit synthetic allowance, `.\scripts\test.ps1` passed **106 Python tests, 37 Inbox tests and all three TypeScript checks**. Shared TypeScript and dashboard Vitest had no test files. The separate Edge Playwright run passed **5/5** browser journeys using synthetic adapters. The dashboard production build passed.
- A read-only SQLite check confirmed **1,719/1,719** crawl URLs checkpointed and zero outstanding failures. The last full run finished on **13 Dec at 22:13:56 IST**. Active-document image references total **14,458**, of which **3 described (0.021%)**, **14,453 pending** and **2 deferred**. The vision ledger records three attempts on 13 Dec UTC. There is **no recorded live sync job or web sync checkpoint**. The daily worker was stopped at inspection, with a prior shutdown in its log. The mocked scheduler regression passed.
- Verified the rejected retrieval candidate against its logged benchmark. The AI development log summarizes tool-assisted work.
- Verified Git exclusions for local environment files, confidential documents, SQLite and sidecars, logs, recordings and generated output. Only the environment template is tracked.
- **Open verification:** The live model sweep and feedback comparison remain incomplete. Held-out Recall@5 is **22/24 (91.7%)**. Image coverage and the first live daily sync remain incomplete. Actual meeting recordings and processed meeting evidence are unverified. Phase 8-A used zero hosted inference.

## Phase 7 Evaluation, Optimization and Security

**Date** 2026-12-13 (IST)

### Retrieval and measured quality

- Preserved the original 24 development labels. Froze 24 separate article-level holdout questions before changing retrieval, from a repeatably shuffled set of indexed support article titles. Optimized the NumPy vector path, expanded candidate discovery, and reranked with short title-and-lead profiles, source diversity and a landing-page preference on navigational queries. The crawler now uses shorter sentence-aware chunks with overlap on new and changed pages. The measured snapshot retained its original chunks, so the evaluation isolates retrieval and reranking.
- All figures below use the same frozen database snapshot. The per-case ranks, timing, and snapshot and label hashes are recorded in `data/eval_cases/phase7-evidence.json`.

| Set | Baseline Recall@5 | Updated Recall@5 | Baseline MRR@5 | Updated MRR@5 | Baseline / initial / warm median |
| --- | ---: | ---: | ---: | ---: | --- |
| Original development | 19/24 (79.2%) | 20/24 (83.3%) | 0.4486 | 0.6611 | 154.71 / 1,743.06 / — ms |
| Article holdout | 21/24 (87.5%) | 22/24 (91.7%) | 0.6840 | 0.8472 | 171.46 / 1,099.07 / 228.93 ms |

- The spreadsheet import overview ranked 92nd in vector discovery and did not enter the first 120 lexical candidates. Static page creation was crowded out by procedural articles, and sidebar configuration by banner and page-layout documents. Text labels competed with the similarly titled article and translation documentation. Image settings competed with several developer photo guides and moved into the top five after reranking. The four other development misses remain. The held-out result falls short of 95%, and first-use profile latency remains a performance cost.

### Synthetic replay and provider limits

- The 20-case fixed synthetic replay verified 15/15 citations and all 20 expected answer/abstention outcomes. Given labelled transcript actions, deterministic scope comparison matched all 20 cases. The Knowledge Brain now displays verified excerpts, so a model cannot append unsupported narrative claims to a valid citation.
- With identical mocked evidence selections on 20 reserved Inbox cases, fact/citation feedback kept all ten correct drafts and converted ten off-topic drafts to abstentions. This isolates the local feedback guard. Live provider draft improvement, answer and citation accuracy, classification accuracy, requirement extraction, scope accuracy, latency and costs across the requested larger comparison remain unmeasured.
- The Phase 7 evaluation runner defines live text comparisons on at least 20 labelled cases per task and a paired feedback run. Preflight blocked the planned run, so no live text results were recorded. The Claude integration remains available.

### Security, images and synchronization

- Replaced executable pickle embedding caches with bounded numeric NumPy files read with pickling disabled. Old caches remain on disk and are ignored. Verified extractive output, credential-safe local configuration, prompt injection, unsupported queries, malformed data, provider failure, authorization, autonomy activation and revocation, high-risk review and mandatory proposal approval. Inbox now accepts indexed image-description citations without weakening UUID validation for documents.
- Two live Gemini vision attempts produced two new descriptions. Exact active-document coverage is **3 described / 14,458 image references (0.021%)**, with **14,453 pending and 2 deferred**. Vision provider charges were not verified.
- The daily worker's timed incremental path, sync checkpoint and removed-source exclusion passed using a controlled clock and mock HTTP. The live full crawl remains **1,719 / 1,719** with no failures. The updated daily scheduler is active, and its first real daily run is pending.
- Updating only dashboard development tooling cleared the eleven prior ESLint-related npm advisories. The final dashboard audit reported zero advisories. The full regression suite passed **106 Python tests, 37 Inbox tests, all three TypeScript checks, dashboard lint and production build, and five Edge Playwright journeys**.

### Reproduce

- Use the ignored `data/phase7-retrieval.db` snapshot with `python scripts/evaluate_knowledge.py --snapshot data/phase7-retrieval.db --reuse-snapshot`. Add `--cases data/eval_cases/phase7-retrieval-holdout.jsonl` for the independent holdout. Use `--legacy-module` with the pre-change `routes_search.py` from the commit titled “Complete Phase 6 enterprise dashboard and integration” to repeat the baseline. Verify the snapshot hash in the evidence file before comparing results.
- Run `python scripts/evaluate_phase7_replay.py` from the repository root and `node --import tsx src/evaluate-feedback.ts` from `modules/inbox-agent` for the synthetic replays. The live text runner requires an operator-verified quota evidence file and sufficient configured budgets before making any request.

No billing changes, real email or proposal deliveries, or GitHub pushes occurred.

## Phase 6 Enterprise UI and end-to-end integration complete

**Date** 2026-12-13 (IST)

- The React TypeScript dashboard now exposes six connected pages with a collapsible sidebar, mobile navigation, Light/Dark/System themes, keyboard focus, and explicit loading, empty and error states. Overview uses service health, Knowledge Brain coverage, crawler checkpoint, Inbox and Meeting queues, and provider telemetry from the three module APIs.
- Knowledge Brain supports source-linked conversations, file and public URL ingestion, crawl and bounded image controls, answer feedback, and token-gated expert corrections. Inbox supports queue filters, intent and risk, cited drafts, editing, human review and category autonomy. Meeting Intelligence shows transcript jobs, capability evidence, clarification questions, tasks, prices, follow-up scope diffs, and proposal review and simulated delivery. The existing MCP tools remain available through their stdio servers.
- Settings stores the company display name, proposal rates and request/token limits separately from provider credentials. Operator writes use the existing expert token. Limits apply to future outbound model traffic in each registry, preserve usage counters, and cannot exceed environment ceilings. Evaluation history has its own ignored SQLite database so saving runs does not contend with crawling. The Evaluations page reads real runs, provider comparisons, operating latency/cost and human feedback.
- The crawler reached a partial checkpoint of **1,712 / 1,719** with seven failures, six from identical content hashes. The targeted retry indexed one new page, recognized six exact duplicates and completed **1,719 / 1,719** with **zero remaining failures**. No valid document or chunk was deleted. Regression coverage also verifies that an existing source with a conflicting update retains its valid data. The updated scheduler is running and the first daily sync remains pending.

### Measured evaluations

The live local retrieval benchmark used **24 labelled questions** on a snapshot of **1,712 indexed documents**. It returned **19/24 in the top five (79.2% Recall@5)**, **MRR@5 0.4486**, and **264.87 ms median retrieval latency**. Both providers matched the intent and risk labels of the same synthetic footer question using one request each.

| Provider | Client latency | Input / output tokens | Estimated USD |
| --- | ---: | ---: | ---: |
| Gemini | 1,037 ms | 40 / 20 | $0.000062 |
| NVIDIA | 4,013 ms | 56 / 166 | $0.000388 |

The comparison covered a single synthetic classification case. No provider charge was verified.

### Verification and local use

- **101 Python tests**, **36 Inbox tests**, all three TypeScript checks, the production dashboard build and **five Edge Playwright journeys** passed. The browser suite used real local module APIs and isolated synthetic model adapters. It exercised invalid ingestion, unauthorized review, grounded Inbox editing, high-risk human review, a follow-up quotation, approval-before-delivery, and persisted evaluation and settings history. Rendered screenshots were inspected at **1,440 px desktop** and **390 px mobile** widths.
- The dashboard runtime npm audit reported zero advisories after updating the router. The full dashboard audit still reports **11 development-only advisories** in ESLint and its tooling dependencies, six high and five moderate. No critical dashboard advisories remain. Runtime SQLite files, browser captures, and credentials stay outside Git.
- Start the workspace with `.\scripts\start.ps1`. Use the existing `KB_EXPERT_REVIEW_TOKEN`, `IA_REVIEW_TOKEN`, and `MI_REVIEW_TOKEN` for protected actions. To repeat browser verification on Windows with Edge installed, run `npm run test:e2e` from `dashboard`.

No billing changes, real deliveries or GitHub pushes occurred.

## Phase 5 Meeting Intelligence complete

**Date** 2026-12-13 (IST)

- Resumed from `1407cc2` and left crawler PID 15436 running. During verification it checkpointed **1,276 / 1,719 URLs**, with seven retryable failures. SQLite quick integrity and foreign-key checks passed. The full crawl and the first daily sync were still pending at that checkpoint.
- Meeting Intelligence accepts one or more ordered UTF-8 transcripts up to 240 KB combined. The Python workflow checkpoints overlapping transcript chunks, preserves source offsets and recent decisions, extracts structured requirements, surfaces clarification questions, validates documented capabilities through the Knowledge Brain search API, and creates task estimates and proposals. Capability claims retain the exact verified passage and citation. Unsupported or partially documented capabilities receive discovery estimates.
- Follow-ups compare against a specific prior project scope. Snapshots retain unchanged work, additions, modifications, removals and exclusions. Additional quotations price the changed and new work using deterministic USD rates, preserve assumptions and task dependencies, and remain drafts until a reviewer approves the current scope. Delivery records are simulated and idempotent. External transcript URIs are stored as references.
- The existing Meeting API now supports processing progress, resumable jobs, requirement and proposal history, scope comparison, metrics and token-gated review. The dashboard routes were registered so the existing tabs and the Meeting workflow render at their normal URLs. The read-only MCP tools inspect proposal review state and compare scope versions.
- Gemini is the explicit temporary provider. The shared registry retains Claude and supplies NVIDIA for controlled comparisons. Transport and validation retries are bounded. Model usage, latency, estimated cost, evidence validation and approval outcomes are persisted. A provider budget stop pauses the workflow and preserves completed checkpoints. Resume after approved provider capacity is restored.

### Verification and comparison

- **99 Python tests**, including 33 Meeting Intelligence tests, and **36 Inbox tests** passed. All three TypeScript checks and the dashboard production build passed. The built bundle contains the Meeting workflow. The suite exercised three clearly labelled synthetic scenarios, including a follow-up, and includes **26 independently labelled cases** across evidence, scope, estimation, proposal safety and the controlled extraction case.
- Both MCP tools passed over stdio against an isolated service. A separate integration test fetched one cited public capability through the actual local Knowledge Brain API on a crawl snapshot, with hosted generation disabled and an offline evidence selector. Approval checks covered missing and invalid tokens, foreign hosts, stale scope, forged pricing in requests, and repeated delivery.
- Gemini and NVIDIA each made **one** request on the same synthetic footer requirement. Both extracted the one expected requirement. This comparison measured one extraction case. Broader provider accuracy, proposal quality and actual recorded meetings were outside the live measurement.

| Provider | Client latency | Input / output tokens | Reference estimate |
| --- | ---: | ---: | ---: |
| Gemini | 693 ms | 285 / 78 | $0.0002805 using the Phase 3D-B paid rates |
| NVIDIA | 16,694 ms | 304 / 453 | $0.001210 using the repository heuristic |

No provider charge was verified. No real proposal delivery, billing change, Claude inference or GitHub push occurred.

### Run locally

Set a private `MI_REVIEW_TOKEN` of at least 16 characters in the launch shell or ignored root environment file. Start the services with `.\scripts\start.ps1` and use the Meeting tab. Configure the default USD rate with `MI_HOURLY_RATE` and role overrides with the JSON object `MI_HOURLY_RATES`. Run the read-only MCP server with `python scripts/meeting_mcp.py`. The comparison command is `python scripts/evaluate_meeting.py footer-single`.

## Phase 4 Inbox Agent complete

**Date** 2026-12-13 (IST)

- Verified the paused checkpoint of **499 / 1,719** URLs, and one retryable failure. Restarted `scripts/knowledge_crawler.py full-and-daily`. A subsequent checkpoint recorded **792 / 1,719**, including **293 new pages and zero updates** in the resumed run. Three URLs returned duplicate content-hash conflicts and remain retryable. SQLite quick integrity and foreign-key checks passed. The crawler stayed active. The daily sync has yet to run.
- The Inbox validates model JSON in strict TypeScript, applies conservative risk overrides, and blocks obvious instruction injection and credential material before model calls. Drafting delegates public documentation retrieval to the Knowledge Brain search API and verifies an exact excerpt before citing it in a Brilliant Directories support reply. A missing or unverifiable answer stays in human review.
- Reviewers can edit, approve, reject, send a manual reply, and record post-delivery corrections in the dashboard. SQLite preserves the draft versions, evidence, feedback, prompt revisions and simulated delivery log. Feedback types map to bounded prompt guidance. Correction text stays in local memory. Each category earns autonomy after 20 consecutive qualifying approvals and simulated sends. Edits, rejections, corrections and grounding failures reset eligibility. High-risk mail always requires human approval.
- The read-only MCP server exposes draft evidence and review state through `review_inbox_draft`, and summarizes feedback, autonomy and metrics through `inbox_quality_summary`. Run it over stdio with `python scripts/inbox_mcp.py` while the Inbox API is active. Set `INBOX_AGENT_PORT` if the service uses a non-default port.
- Runtime telemetry records review and send outcomes, model and retrieval latency, token usage and estimated cost. Gemini is the explicit temporary production-path provider. Claude remains wired through the same shared registry. NVIDIA is available through the bounded comparison runner. Provider request and token limits remain shared with Knowledge Brain, and no fallback was added.

### Verification and comparison

- **66 Python tests and 36 Inbox tests**, all three TypeScript checks, and the dashboard production build passed. Security coverage includes reviewer authentication, host and origin restrictions, malformed model output, fabricated evidence, risky mail with earned autonomy, stale drafts, duplicate approval, and concurrent actions. The MCP stdio handshake and both tool calls passed against an isolated Inbox using a simulated manual reply.
- The Inbox reuses **52 seeded emails** and adds **22 separately labelled evaluation cases**. The offline tests exercise the labels and deterministic risk overrides with mocked provider responses. One labelled synthetic footer-settings email was compared live, with one request each to Gemini and NVIDIA. Both returned the expected inquiry intent and low risk. This single example measures neither overall model accuracy nor draft quality.

| Provider | Client latency | Input / output tokens | Reference estimate |
| --- | ---: | ---: | ---: |
| Gemini | 1,046 ms | 177 / 84 | $0.0002631, using the Phase 3D-B paid rates |
| NVIDIA | 5,525 ms | 197 / 211 | $0.000619, using the repository heuristic |

No actual provider charge was verified. No real email, billing change, Claude inference, or GitHub push occurred.

### Run locally

Set `IA_REVIEW_TOKEN` to a private value in the shell that launches `.\scripts\start.ps1`. Enter the same value into the Inbox dashboard to enable review actions. The launcher uses the existing root Inbox database by default. To repeat a bounded comparison, run `node --import tsx src/evaluate.ts footer` from `modules/inbox-agent` with the local Knowledge Brain API running. The runner accepts up to three explicit case IDs and uses the existing provider budgets.

## Development paused at Phase 3D-C

**Saved checkpoint** 2026-12-13 12:26:54 IST

- Sent Ctrl+C to the crawler's private Windows console and verified that it exited. No project service was listening on its normal ports after shutdown. The crawl run is marked paused. Its checkpoint retains **499 of 1,719 processed URLs**, with **one failed URL** eligible for retry.
- The local Knowledge Brain retains **501 completed documents, 632 chunks and 632 embeddings**. One image description is indexed and **4,137 image references** remain pending. The project databases, image cache database, and retrieval snapshot passed SQLite quick integrity and foreign-key checks. Database and cache contents remain local and ignored by Git.
- The previous implementation checkpoint passed 65 Python tests, seven Inbox tests, all TypeScript checks, and the dashboard build. The benchmark snapshot and 24 checked-in questions are recorded below. No additional API requests were made while pausing.

### Resume

1. Start the crawler with `python scripts/knowledge_crawler.py full-and-daily` when development resumes. It reads the existing SQLite checkpoint and retries failed and unprocessed URLs. Daily synchronization runs only while that worker is active.
2. Start the local services with `.\scripts\start.ps1`. The ignored environment explicitly selects Gemini for development and vision. Automatic fallback is disabled.
3. Continue bounded image processing and observe the first actual daily sync after the full crawl. Use the existing benchmark snapshot for comparable retrieval metrics.

## Phase 3D-C Knowledge Brain completion

**Date** 2026-12-13 (IST)

- **Crawler and daily sync.** The dedicated `full-and-daily` worker resumed the Brilliant Directories support sitemap and checkpoints each URL. A process lock prevents duplicate crawls and syncs. The worker uses one request at a time, at least two seconds between pages, robots rules, and bounded retries. At 12:24 IST, the active worker had checkpointed **419 of 1,719 URLs**, with **one failed URL retained for retry**. The local database passed SQLite quick integrity and foreign-key checks. Incremental sync removes missing sources only after complete sitemap discovery, sends conditional requests, and checks the full source. Its daily timer uses persisted run history. A live daily cycle has not elapsed.
- **Images and provider.** Gemini is explicitly configured for temporary text and vision development. The official Claude adapter remains available, with automatic fallback disabled. Two live Gemini requests returned HTTP 200. One publicly documented screenshot was described and indexed (1,108 input and 92 output tokens), and one grounded answer on free trial periods cited its verified source (1,092 input and 103 output tokens). At the checkpoint, one image was described and 3,289 remained pending. The queue links images to documents, caches descriptions by image hash and model, enforces a durable daily attempt limit, and exposes status for pending, deferred, skipped and failed work. Remaining images are processed through the bounded image endpoint. The crawl worker makes no model calls.
- **Knowledge workflows.** File and public URL ingestion index readable text and return durable job records. The chatbot maintains bounded conversation history, verifies quotes before attributing sources, abstains on unsupported requests and opens an expert review. Only a token-authorized approval indexes a correction. Removed documents are excluded from keyword, vector, hybrid and MCP retrieval. Regression tests exercise unsupported questions and injection in addition to ingestion, quote validation, image caching, and review authorization.
- **Retrieval benchmark.** On a fixed snapshot of 363 documents and 449 chunks with embeddings, local MiniLM hybrid search put the independently labelled source in the top five for **21/24 questions (87.5% Recall`5)**. **MRR`5 was 0.6632**, and the separate full-ranking run gave **MRR 0.6758**. Warm local top-five latency, including query embedding, was **49.76 ms median / 107.94 ms p95**. Labels were fixed before measurement and identify one relevant source per question. Snapshot SHA-256 `cba602b87e572d420522bad4998ec857b6251cfca8467e5497cc8c913943a5bb`. Re-run locally with `python scripts/evaluate_knowledge.py --snapshot data/phase3d-c-retrieval.db --reuse-snapshot`.
- **Verification and boundaries.** The offline suite passed 65 Python and seven Inbox tests. All TypeScript checks and the dashboard production build passed. No Claude inference, billing changes, credential disclosure occurred. Source and benchmark cases are versioned locally. The live database, SQLite sidecars, ignored evaluation snapshot, and runtime caches are excluded from Git.

**Still pending.** The worker is completing the full crawl and will perform its next incremental pass on the daily timer while it remains running. No live removal or daily-cycle execution was observed during this phase. The queued images are awaiting bounded processing.

## Phase 3D-B controlled live verification

**Date** 2026-12-13 (IST)

**Result.** Gemini completed text and vision probes. NVIDIA completed the comparison probe. Claude produced no completed generation. No fallback or model substitution occurred.

| Inference | Result | Latency | Input / output tokens | Estimated USD |
| --- | --- | ---: | ---: | ---: |
| Claude basic text | No completed generation | 528 ms | Not measured | Not measured |
| Claude structured JSON | Skipped after the failed text probe | — | — | — |
| Gemini basic text | HTTP 200, expected short reply | 1,437 ms | 5 / 1 | $0.0000040 |
| Gemini vision | HTTP 200, identified red in a synthetic 32 ? 32 PNG | 1,532 ms | 1,098 / 1 | $0.0003319 |
| Gemini structured JSON | HTTP 200, parsed and matched the expected object using JSON MIME mode | 944 ms | 7 / 9 | $0.0000246 |
| NVIDIA basic text | HTTP 200, expected short reply | 736 ms | 20 / 14, including 11 reasoning tokens in output | $0.0000480 using the repository heuristic. Provider price and charge unverified. |

The three Gemini probes totalled **$0.0003605** using reference token rates. Costs in the table are estimates.

The run made one Claude attempt, three Gemini attempts and one NVIDIA attempt, with zero retries. It used synthetic text and a generated image.

**Regression.** `scripts/test.ps1 -PythonOnly` passed all 60 tests, including provider adapters, request budgets, caching, explicit routing, and RAG. No application code or configuration changed in Phase 3D-B.

## Phase 3D-A verified baseline

**Date** 2026-12-13 (IST)

- The root `.env` loads the configured Claude, Gemini, and NVIDIA keys without displaying them. Official Claude is the default LLM, Gemini is the default vision and an explicit supporting text provider, Nemotron is an explicit evaluation provider, and MiniLM handles local embeddings. The legacy gateway configuration and smoke scripts were removed.
- The registry enforces configurable request, output and estimated token limits. Streaming and retries count toward the limits. Completed non-stream replies can use a bounded in-memory cache. Automatic fallback is disabled.
- PowerShell startup and test commands run with the corrected module paths and report command failures. All three API health endpoints, the dashboard, and all three dashboard health proxies returned HTTP 200 on separate loopback ports with temporary databases and hosted request limits set to zero. The dashboard production build and all three TypeScript checks passed.
- Offline regression reported **60 Python and 7 Inbox tests passed**. Existing crawler placeholders were replaced by tests of additions, unchanged and updated pages, removals, conditional requests, and checkpoint recovery. Mocked Claude and Gemini tests cover requests, caching, budgets, and explicit provider selection. Shared TypeScript and the dashboard have no Vitest suites.
- Search and answer responses use document-level source URLs and titles when chunk metadata omits them. Hybrid scores use the calculated reciprocal-rank score. Crawler updates replace old embeddings and FTS entries, and failed URLs remain eligible for retry. The existing database and journal fingerprints stayed unchanged. Knowledge Brain retains 10 documents, 11 chunks, 11 indexed embeddings, and its checkpoint of 6 processed URLs out of 1,719. The local disk cache retains 26 embedding files.
- Credential copies were removed from project files. Git excludes the root environment, confidential documents, SQLite databases and sidecars, runtime caches, and generated output. Existing service processes on the standard ports were left running. No live LLM requests or billing changes occurred.

### Remaining Phase 3D work

- Phase 3D-B records completed generations and probes that could not be evaluated.
- Complete file and URL ingestion, wire Gemini image processing, add durable background crawl progress, and remove the incremental pilot sampling limit after testing a bounded full crawl.
- Implement structured Inbox classification and grounded drafts, and wire Meeting extraction through estimates and mandatory proposal approval.
- Add the retrieval benchmark and evaluation cases, and wire dashboard evaluation and MCP API routes.

## Historical implementation notes

**Date:** 2026-12-13
**Phase:** Foundation Hardening Complete — **PAUSED** (Phase 3A pending)
**Architecture Version:** 2.0
**Last Updated:** 2026-12-13 00:47

---

## ✅ Completed: Foundation Implementation

### Monorepo Structure
```
ai-business-assistant/
├── modules/
│   ├── knowledge-brain/       ✅ FastAPI + SQLite + FTS5 + sqlite-vec
│   ├── inbox-agent/           ✅ Fastify + TypeScript + better-sqlite3
│   └── meeting-intelligence/  ✅ FastAPI + SQLite + FTS5 + sqlite-vec
├── dashboard/                 ✅ React + TypeScript + Vite + HTMX-style
├── shared/
│   ├── python/                ✅ Config, DB, Model Adapters, Eval, Security, MCP
│   └── typescript/            ✅ Config, API Client
├── config/                    ✅ settings.yaml
├── data/
│   ├── eval_cases/            ✅ Directory ready
│   └── prompts/v1/            ✅ Directory ready
├── scripts/                   ✅ setup.ps1, start.ps1, test.ps1
├── .gitignore                 ✅ Comprehensive
├── .env.example               ✅ All placeholders
├── README.md                  ✅ Complete documentation
└── DEVELOPMENT_STATUS.md      ✅ This file
```

### Core Infrastructure

| Component | Status | Details |
|-----------|--------|---------|
| **Configuration** | ✅ Complete | `pydantic-settings` + `zod-env`, typed, validated |
| **Database Layer** | ✅ Complete | SQLite per module, FTS5, sqlite-vec with NumPy fallback |
| **Model Adapters** | ✅ Complete | NVIDIA, OpenAI, Anthropic, Ollama + Vision adapters |
| **Security** | ✅ Complete | Prompt injection detection, input sanitization, JSON validation |
| **Evaluation Harness** | ✅ Complete | 20 cases/module, multi-model, quality/latency/cost/safety |
| **MCP Tools** | ✅ Complete | `search_knowledge_base`, `ingest_url` via stdio |
| **Prompt Versioning** | ✅ Ready | `data/prompts/v1/` structure, Git-tracked |

### Module 1: Knowledge Brain (Port 8001)

| Feature | Status | Implementation |
|---------|--------|----------------|
| FastAPI app with lifespan | ✅ | `modules/knowledge-brain/src/main.py` |
| Health endpoint | ✅ | `/health` with dependency status |
| File ingestion (PDF, DOCX, etc.) | ✅ | `routes_ingest.py` - upload, hash dedup, job tracking |
| URL ingestion | ✅ | `routes_ingest.py` - async fetch, metadata |
| Sitemap ingestion | 🟡 Stub | API ready, crawler not implemented |
| Hybrid search (BM25 + Vector) | ✅ | `routes_search.py` - FTS5 + sqlite-vec/NumPy, RRF |
| Grounded answer with citations | ✅ | `routes_search.py` - LLM + context, abstention |
| Expert feedback API | ✅ | `routes_feedback.py` - rating, correction, tags |
| Incremental sync | 🟡 Stub | `routes_sync.py` - checkpoints table, API ready |
| MCP stdio server | ✅ | `shared/python/mcp_tools.py` - 2 tools |

### Module 2: Inbox Agent (Port 8002)

| Feature | Status | Implementation |
|---------|--------|----------------|
| Fastify app with plugins | ✅ | `modules/inbox-agent/src/main.ts` |
| Health endpoint | ✅ | `/health` |
| 50 email fixtures | ✅ | `src/db.ts` - 5 categories, realistic content |
| Email listing/filtering | ✅ | `routes/emails.ts` - paginated, categorized |
| Rule-based classification | ✅ | `routes/emails.ts` - keyword-based, extensible |
| Grounded draft generation | ✅ | `routes/emails.ts` - calls Module 1 `/search` |
| Versioned drafts | ✅ | `routes/drafts.ts` - PATCH creates new version |
| Human approval workflow | ✅ | `routes/drafts.ts` - approve/reject with logging |
| 20-draft autonomy gate | ✅ | `routes/drafts.ts` + `routes/policies.ts` - counter per category |
| Deterministic revocation | ✅ | `routes/policies.ts` - emergency override |
| High-risk approval | ✅ | `routes/policies.ts` - category-based thresholds |
| Simulated delivery | ✅ | `routes/drafts.ts` - logs to `sent_emails_log` |
| Feedback learning | ✅ | `routes/feedback.ts` - edit tracking, pattern tags |
| Autonomy policies API | ✅ | `routes/policies.ts` - CRUD + revoke |

### Module 3: Meeting Intelligence (Port 8003)

| Feature | Status | Implementation |
|---------|--------|----------------|
| FastAPI app with lifespan | ✅ | `modules/meeting-intelligence/src/main.py` |
| Health endpoint | ✅ | `/health` |
| Meeting CRUD | ✅ | `routes_meetings.py` - transcript upload, text storage |
| Pipeline trigger | 🟡 Stub | `routes_meetings.py` - job ID returned |
| Requirements versioning | ✅ | `routes_requirements.py` - create, list, version history |
| Capability verification | ✅ | `routes_verification.py` - calls Module 1, stores evidence |
| Deterministic estimation | ✅ | `routes_estimation.py` - role × complexity × priority |
| Cost summary | ✅ | `routes_estimation.py` - blended rate, breakdown |
| Proposal generation | ✅ | `routes_proposals.py` - versioned, approval required |
| Mandatory approval | ✅ | `routes_proposals.py` - draft → approve/reject |
| Scope diffing | ✅ | `routes_proposals.py` - added/modified/removed/oos |

### Dashboard (Port 5173)

| Feature | Status | Implementation |
|---------|--------|----------------|
| React + TypeScript + Vite | ✅ | `dashboard/` |
| Tabbed navigation | ✅ | `App.tsx` - 5 tabs |
| Knowledge Brain tab | ✅ | `KnowledgeTab.tsx` - search, answer, results table |
| Inbox Agent tab | ✅ | `InboxTab.tsx` - email queue, draft, policies |
| Meeting Intelligence tab | ✅ | `MeetingTab.tsx` - meetings, requirements, proposals |
| Evaluation tab | ✅ | `EvalTab.tsx` - run config, results table |
| MCP Tools tab | ✅ | `MCPTab.tsx` - tool list, invoke with JSON |
| Shared styles | ✅ | `styles.css` - design system |

### Scripts

| Script | Status | Features |
|--------|--------|----------|
| `setup.ps1` | ✅ | Prereq check, uv/pip/npm installs, DB init, .env creation |
| `start.ps1` | ✅ | Starts 4 services in separate windows, browser open |
| `test.ps1` | ✅ | pytest + vitest + ruff + eslint + tsc --noEmit |

---

## 🟡 Partially Implemented (Stubs Ready for Phase 2)

| Feature | Module | Gap |
|---------|--------|-----|
| Sitemap crawler | Knowledge Brain | Polite crawling, batching, resumable checkpoints |
| Incremental sync | Knowledge Brain | Daily cron, removal detection via hash/ETag |
| Multimodal image understanding | Knowledge Brain | LLaVA integration (GGUF or NIM) |
| LLM-based classification | Inbox Agent | Replace rule-based with structured LLM output |
| Full meeting pipeline | Meeting Intelligence | Extractor → Clarifier → Verifier → Estimator → Proposer |
| Evaluation cases | All | 20 JSONL cases per module needed |
| Prompt files | All | `data/prompts/v1/*.txt` need content |

---

## 🔴 Known Blockers & Risks (Updated)

| Risk | Severity | Mitigation |
|------|----------|------------|
| **sqlite-vec on Windows** | High | Extension fails to load. NumPy fallback implemented and tested - working. |
| **NVIDIA NIM access** | Medium | Requires NGC API key. Configured as default provider. Keep Ollama as optional fallback. |
| **LLaVA vision model** | Medium | 4.5GB GGUF download needed. NIM API alternative if key available. |
| **Long transcript context** | High | 60-min transcript > 8k tokens. Chunking + hierarchical summary needed. |
| **Single-dev context switching** | High | Strict phase gates, no parallel work. All 4 services run via `start.ps1`. |

---

## ✅ Hardening Pass Complete - Ready for Phase 2

**All acceptance criteria met:**
- ✅ Zero test failures (34 Python + 7 TypeScript)
- ✅ Zero teardown errors (Windows WAL cleanup fixed)
- ✅ Zero TypeScript compilation errors (tsc --noEmit clean)
- ✅ All four services running successfully (8001, 8002, 8003, 5173)
- ✅ Working FTS5 and vector retrieval on populated test data
- ✅ NVIDIA configuration ready for authorized live testing
- ✅ No fabricated results - all metrics measured from live services

---

## 📋 Next Phase: Business Logic Implementation (Days 2-4)

### Day 2: Knowledge Brain Hardening
- [ ] Implement sitemap crawler with `httpx` + `trafilatura`
- [ ] Add LLaVA vision via `llama-cpp-python` or NIM
- [ ] Implement incremental sync with removal detection
- [ ] Create 20 evaluation cases for KB
- [ ] Add cross-encoder reranker (optional)

### Day 3: Inbox Agent + Meeting Intelligence
- [ ] Replace rule classifier with LLM + Zod structured output
- [ ] Implement feedback learning → few-shot update
- [ ] Build meeting pipeline: Extractor → Clarifier → Verifier → Estimator → Proposer
- [ ] Add transcript chunking for long contexts
- [ ] Create 20 evaluation cases each for IA + MI

### Day 4: Evaluation + Polish
- [ ] Run full evaluation across NVIDIA/OpenAI/Anthropic/Ollama
- [ ] Generate CSV report with latency/cost/quality/safety
- [ ] Prompt injection test cases (20 adversarial)
- [ ] Windows installer verification
- [ ] Documentation finalization

---

## 🧪 Test Results (Foundation)

All tests passing as of 2026-12-13:

| Test Suite | Status | Count |
|------------|--------|-------|
| Python unit tests (pytest) | ✅ Passed | 34 |
| TypeScript unit tests (vitest) | ✅ Passed | 7 |
| Python linting (ruff) | ✅ Clean | - |
| TypeScript linting (eslint) | ⚠️ Not run | - |
| Type checking (tsc --noEmit) | ✅ Clean | 2 modules |
| Integration tests (health endpoints) | ✅ Verified | 4 services |
| sqlite-vec compatibility | ⚠️ Fallback active | NumPy |

**Zero test failures. Zero teardown errors.**

---

## ✅ Service Verification Results (2026-12-13)

| Service | Port | Direct Health | Dashboard Proxy | Notes |
|---------|------|---------------|-----------------|-------|
| Knowledge Brain | 8001 | ✅ 200 OK | ✅ `/api/kb/health` | Search latency ~22s (cold), empty DB |
| Inbox Agent | 8002 | ✅ 200 OK | ✅ `/api/ia/health` | 52 email fixtures loaded |
| Meeting Intelligence | 8003 | ✅ 200 OK | ✅ `/api/mi/health` | 1 meeting created |
| Dashboard | 5173 | ✅ 200 OK | N/A | React + Vite, proxies working |

**Frontend-to-backend connectivity verified via Vite proxy:**
- `/api/kb/*` → Knowledge Brain (8001)
- `/api/ia/*` → Inbox Agent (8002)
- `/api/mi/*` → Meeting Intelligence (8003)

**Graceful shutdown verified:** All services respond to SIGTERM.

---

## 📦 Files Modified During Hardening Pass

| File | Change |
|------|--------|
| `modules/knowledge-brain/src/knowledge_brain/api/routes_search.py` | Fixed FTS5 MATCH with `_escape_fts5_query()` for safe parameterized queries |
| `modules/knowledge-brain/tests/test_db.py` | Added FTS5 escape tests, fixed Windows WAL teardown with `_force_close_connections()` |
| `modules/inbox-agent/src/types.ts` | **New** - Type-safe database row interfaces |
| `modules/inbox-agent/src/routes/emails.ts` | Added typed `EmailRow`, `EmailWithParsedLabels` |
| `modules/inbox-agent/src/routes/drafts.ts` | Added typed `DraftRow`, `EmailRow`, `PolicyRow` |
| `modules/inbox-agent/src/routes/feedback.ts` | Added typed `FeedbackRow`, `PolicyRow` |
| `modules/inbox-agent/src/routes/policies.ts` | Added typed `PolicyRow` |
| `modules/inbox-agent/src/main.ts` | Fixed pino CommonJS import with `(pino as any)()` |
| `modules/inbox-agent/tsconfig.json` | Fixed rootDir, paths to use compiled `dist/` |
| `modules/inbox-agent/vitest.config.ts` | **New** - Added `@shared` alias for tests |
| `modules/inbox-agent/tests/db.test.ts` | Fixed test isolation, updated fixture count to 52 |
| `shared/python/src/ai_assistant_shared/config.py` | Updated NVIDIA model to `nvidia/nemotron-3-ultra-550b-a55b` |
| `.env.example` | Updated NVIDIA model default |
| `dashboard/vite.config.ts` | Fixed proxy rewrite rules |

---

## 📦 Dependencies Installed (After setup.ps1)

### Python (per module venv or shared)
```
fastapi>=0.109.0
uvicorn[standard]>=0.27.0
pydantic>=2.6.0
pydantic-settings>=2.2.0
httpx>=0.26.0
sentence-transformers>=2.5.0
numpy>=1.26.0
trafilatura>=1.6.0
selectolax>=0.3.0
python-multipart>=0.0.6
PyMuPDF>=1.23.0
python-docx>=1.1.0
mcp>=1.0.0
loguru>=0.7.0
pytest>=7.4.0
pytest-asyncio>=0.23.0
ruff>=0.1.0
```

### Node.js (per module)
```
fastify>=4.24.0
zod>=3.22.4
better-sqlite3>=9.4.0
@fastify/cors>=8.4.0
@fastify/sensible>=5.5.0
pino>=8.16.0
pino-pretty>=10.2.0
typescript>=5.3.0
tsx>=4.6.0
vitest>=1.0.0
eslint>=8.55.0
@typescript-eslint/eslint-plugin>=6.13.0
@typescript-eslint/parser>=6.13.0
react>=18.2.0
react-dom>=18.2.0
react-router-dom>=6.20.0
axios>=1.6.0
vite>=5.0.0
@vitejs/plugin-react>=4.2.0
```

---

## ✅ Foundation Verification Checklist

Run these commands after `setup.ps1` and `start.ps1`:

```powershell
# 1. All health endpoints respond
curl http://localhost:8001/health
curl http://localhost:8002/health
curl http://localhost:8003/health

# 2. Dashboard loads
start http://localhost:5173

# 3. Knowledge Brain search works
curl -X POST http://localhost:8001/api/v1/search -H "Content-Type: application/json" -d '{"query": "test", "top_k": 5}'

# 4. Inbox Agent lists 50 emails
curl http://localhost:8002/api/v1/emails

# 5. Meeting Intelligence creates meeting
curl -X POST http://localhost:8003/api/v1/meetings -H "Content-Type: multipart/form-data" -F "title=Test"

# 6. All tests pass
.\scripts\test.ps1
```

---

## 🎯 Approval Gate

**Foundation complete.** Ready for Phase 2 (Business Logic) upon approval.

**Outstanding decisions needed:**
1. Confirm LLaVA vision approach: local GGUF vs NVIDIA NIM
2. Confirm NVIDIA NIM API key availability
3. Approve evaluation case generation strategy (manual vs synthetic)

**Recommendation:** Proceed with Phase 2 using Ollama local models for development, swap to NVIDIA NIM for final evaluation.

---

## ⏸️ Checkpoint: Phase 3B Complete — Knowledge Brain Crawling Implemented (2026-12-13 09:15)

**Status:** Phase 3B (Knowledge Brain Crawling & Incremental Sync) Complete. Phase 3C pending approval.

### Phase 3B Completed — Knowledge Brain Crawler Implemented & Verified

| Component | Status | Details |
|-----------|--------|---------|
| Sitemap Discovery | ✅ | Discovers 1719 URLs from `https://support.brilliantdirectories.com/support/sitemap.xml` including nested sitemaps |
| Robots.txt Compliance | ✅ | Parses robots.txt, respects crawl-delay, respects Disallow rules |
| Bounded Concurrency | ✅ | Configurable semaphore (default 3) |
| Crawl Delay | ✅ | Configurable delay (default 2s) + robots.txt delay |
| Retry with Backoff | ✅ | Exponential backoff (1s, 2s, 4s) for 429/5xx |
| Content Extraction | ✅ | trafilatura + selectolax fallback, extracts title, headings, content, images, metadata |
| Clean Content | ✅ | Removes scripts, styles, nav, footer, ads, popups |
| Article Metadata | ✅ | Title, headings, images with alt/context, timestamps |
| SQLite Storage | ✅ | Documents, chunks, FTS5, embeddings (NULL placeholder), content hashes |
| Content Deduplication | ✅ | SHA-256 content hash prevents re-ingestion |
| Resumable Checkpoints | ✅ | Persistent checkpoints in `crawl_checkpoints` table |
| Resumable Batch Crawling | ✅ | Processes from last checkpoint, saves every 10 articles |
| Incremental Sync | ✅ | Detects added/updated/removed articles via content hash + sitemap |
| Added Articles | ✅ | Ingests new URLs from sitemap |
| Updated Articles | ✅ | Detects content hash changes, refreshes content |
| Unchanged Articles | ✅ | Skips via content hash comparison |
| Removed Articles | ✅ | Marks as `status = 'removed'` in database |
| Daily/Manual Sync API | ✅ | `/api/v1/crawl/run` and `/api/v1/sync/incremental` endpoints |
| Progress Reporting | ✅ | Logs progress every 20 articles, final summary |
| Error Handling | ✅ | Per-article error tracking, continues on failure |

### Pilot Crawl Results (20 articles)
| Metric | Value |
|--------|-------|
| Total Discovered | 1,719 URLs |
| Processed (pilot limit) | 20 |
| New Articles | 20 |
| Updated | 0 |
| Failed | 0 |
| Duration | 48.76s |
| Chunks Created | 22 |
| Web Documents in DB | 20 |

### Incremental Sync Verification
| Metric | Value |
|--------|-------|
| Discovered URLs | 1,719 |
| Processed (sync check) | 52 |
| New Articles | 2 |
| Updated | 0 |
| Failed | 0 |
| Duration | <1s |

### Files Created/Modified (Phase 3B + 3C Progress)
| File | Change |
|------|--------|
| `modules/knowledge_brain/ingestion/crawler.py` | **New** - Full crawler with incremental sync, conditional requests, embeddings |
| `modules/knowledge_brain/ingestion/embeddings.py` | **New** - Local sentence-transformer embeddings with batching + caching |
| `modules/knowledge_brain/ingestion/retrieval.py` | **New** - Hybrid retrieval (FTS5 + vector) with RRF fusion |
| `modules/knowledge_brain/api/routes_ingest.py` | Added `/crawl/run`, `/sync/incremental`, `/ingest/sitemap` endpoints |
| `shared/python/db.py` | Added `crawl_checkpoints`, `last_modified`/`etag` columns, nullable `embedding` |
| `modules/knowledge_brain/ingestion/retrieval.py` | **New** - Hybrid retrieval (FTS5 + vector) with RRF |
| `modules/knowledge_brain/ingestion/embeddings.py` | **New** - Local sentence-transformer embeddings with batching + caching |
| `scripts/pilot_crawl.py` | **New** - Pilot crawl runner |
| `scripts/fix_embeddings.py` | **New** - Schema fix utility |
| `scripts/check_db.py` | **New** - Schema verification utility |
| `modules/knowledge_brain/tests/test_crawler.py` | **New** - 18 tests (17 pass, 1 skipped) |
| `shared/python/config.py` | Fixed env file path resolution |

### Phase 3C Progress (Knowledge Brain Multimodal + Hybrid RAG)
| Task | Status | Details |
|------|--------|---------|
| 1. Incremental sync optimization (lastmod, ETag, Last-Modified) | ✅ | Conditional requests with 304 handling |
| 2. Crawler tests (added/updated/removed/unchanged, interrupted, incomplete) | ✅ | 17 pass, 1 skipped (integration) |
| 3. Local sentence-transformer embeddings + batch + cache | ✅ | `embeddings.py` with `LocalEmbedder` + `EmbeddingCache` |
| 4. Hybrid retrieval (FTS5 + vector) + RRF | ✅ | `retrieval.py` with RRF fusion |
| 5. Screenshot/image ingestion + article linkage | ✅ | `images.py` with hashing, caching, article linkage |
| 6. Anthropic Claude adapter (text/vision/structured) | ✅/❌ | **Adapter ready**, but APINEX endpoint requires paid subscription for all models (402 Payment Required on all "free" models) |
| 7. Retrieval eval (20 questions on pilot articles) | ⏳ | Pending |
| 8. Resumable full crawl (background, progress reporting) | ⏳ | Crawler supports resumable, needs background runner |
| 9. Stale chunk/embedding cleanup on update/remove | ✅ | `_process_article` deletes old chunks on update |

### Regression Tests
| Suite | Passed | Total |
|-------|--------|-------|
| Python (pytest) | 51 | 52 (1 skipped) |
| TypeScript (vitest) | 7 | 7 |
| TypeScript (tsc) | Clean | 2 modules |

### API Endpoint Verification
| Endpoint | Test Result |
|----------|-------------|
| `POST /api/v1/crawl/run` | ✅ 5/5 articles processed, 0 errors |
| `POST /api/v1/sync/incremental` | ✅ 52 articles checked, 2 new found, 0 errors |
| `GET /health` | ✅ Healthy |

### Pilot Crawl Results (20 articles)
| Metric | Value |
|--------|-------|
| Total Discovered | 1,719 URLs |
| Processed (pilot limit) | 20 |
| New Articles | 20 |
| Failed | 0 |
| Duration | 61.75s |
| Chunks Created | 42 |

### Files Updated
- `NVIDIA_API_FEASIBILITY_REPORT.md` — Updated with live test results
- `DEVELOPMENT_STATUS.md` — This checkpoint
- `README.md` — Unchanged

### Git Status
- `.env` excluded (in `.gitignore`)
- No secrets staged
- Only `.env.example` template tracked

### Development checkpoint

### Next Session Resume Point (Phase 3C Remaining)
1. Run `.\scripts\start.ps1` to restart all 4 services
2. Implement image/screenshot ingestion with article linkage, image hashing, caching
2. Implement Anthropic Claude adapter (text, vision, structured outputs)
3. Create 20 evaluation questions and run retrieval benchmark
4. Start polite background full crawl with progress reporting
5. Ensure stale chunk/embedding cleanup on update/remove
