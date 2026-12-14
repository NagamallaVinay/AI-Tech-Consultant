# Submission checklist

This checklist records project evidence and outstanding verification.

| Requirement | Status | Evidence or gap |
| --- | --- | --- |
| Three connected applications and dashboard | Completed | Knowledge Brain, Inbox Agent and Meeting Intelligence, with local API integration through the dashboard. |
| Local setup and one-command startup | Completed | Earlier isolated setup log reports completion. Phase 8-A rerun returned HTTP 200 for all three direct API checks, all three proxied checks and the dashboard. |
| Knowledge ingestion, retrieval, citations and expert review | Completed | Public-source and local file workflows, citation verification, abstention and token-gated corrections. |
| Full public documentation crawl | Completed | 1,719 of 1,719 URLs checkpointed, zero outstanding failures. Six exact duplicates resolved without adding duplicate documents. |
| Current daily synchronization | Partially completed | Scheduler and removal logic covered by mocked tests. Live database has no sync job or marker. The daily worker was stopped at inspection. |
| Image grounding and coverage | Partially completed | Vision queue, deduplication and daily cap tested. 3 of 14,458 active references described (0.021%), 14,453 pending and 2 deferred. |
| Retrieval quality target | Partially completed | 22/24 held-out Recall@5 (91.7%), below 95%. |
| Inbox triage, grounding, human approval, feedback and autonomy | Completed | Seeded synthetic emails, deterministic high-risk rules, simulated sending, edit/review controls and category-level autonomy tests. |
| Meeting extraction, quote, follow-up and proposal approval | Completed | Synthetic scenarios and browser verification cover the workflow. Delivery is simulated. |
| Meeting recordings and processed evidence | Unverified | The repository includes synthetic scenarios and a processing guide. Actual recordings and processed workflow evidence remain unverified. |
| Offline regressions, TypeScript checks and production build | Completed | See the dated Phase 8-A record in [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md). |
| Live model comparison and paired feedback evaluation | Incomplete | Bounded Gemini and NVIDIA probes ran. The broader comparison and live feedback ablation did not run. |
| Claude inference | Incomplete | The adapter is available. The recorded probe produced no completed generation. |
| README, design, evaluations and AI disclosure | Completed | All four documents are in the repository. |
| Demonstration video | Incomplete | A walkthrough covers approval and a reproducible rejection. A finished video remains unverified. |
| Git exclusions | Completed | Git excludes local credentials, databases and recordings. |
| External deployment dependency review | Unverified | The isolated setup reported npm advisories in shared TypeScript and Inbox. Current runtime applicability remains unverified. |

[Measured results](EVALS.md) | [Meeting recording guide](MEETING_RECORDING_GUIDE.md) | [Demonstration script](DEMO_SCRIPT.md)
