# Design

## 1. Problem and architecture

Brilliant Directories support and consulting work starts with different inputs but needs the same product facts. A support email may need a cited explanation or a human decision about risk. A discovery meeting needs requirements anchored to what the client said, product capability evidence, a price and explicit proposal approval. This design keeps those inputs, decisions and records within their own modules while sharing product retrieval.

```text
                React dashboard / loopback proxy
                 |              |             |
          Knowledge Brain    Inbox Agent     Meeting Intelligence
          FastAPI / Python   Fastify / TS   FastAPI / Python
                 ^              |             |
                 +--- search ---+--- search --+
                 |              |             |
          KB SQLite          Inbox SQLite    Meeting SQLite
          FTS5 + vectors     drafts/policy   jobs/scope/proposals
```

The dashboard exposes overview, knowledge, inbox, meetings, evaluations and settings. Each module owns its database and API. Inbox and Meeting call Knowledge Brain search rather than maintaining a second document index. Inbox uses Knowledge Brain's local model bridge, which shares request accounting with the Knowledge Brain registry. Meeting uses the shared Python model adapters and its own registry. Local MCP tools expose knowledge operations and read-only Inbox and Meeting review data.

Hosted calls have configurable request and estimated-token ceilings. Shared workspace controls can tighten limits within the environment ceilings and change company display information and future quoting rates. A process restart does not provide evidence of additional account quota. The application records simulated email and proposal delivery in SQLite.

### Key choices

| Decision | Reason |
| --- | --- |
| SQLite per module | Durable review and version history with simple local startup |
| FastAPI and Fastify | Python for retrieval and meeting agents, typed TypeScript for Inbox workflows |
| Approval before delivery | Reviewers control sensitive replies and all proposals |
| Offline testing and bounded live probes | Repeatable evidence with controlled model usage |

<!-- pagebreak -->

## 2. Knowledge Brain

```text
Public sitemap / file / URL
  -> extract text and metadata -> chunk -> MiniLM embeddings + FTS5
  -> hybrid candidate search -> title-and-lead rerank
  -> verified excerpts + source links, or abstain and queue review
```

The crawler checks robots rules, checkpoints individual URLs and maintains one worker lock. Incremental synchronization reuses available validators and marks removed content only after complete sitemap discovery. Exact duplicates preserve the existing canonical source and evidence. Search excludes removed documents. A controlled clock and mocked crawler verified the scheduled path and removal behavior. The Phase 8-A database check found no scheduled sync run or web sync marker. The separate daily worker was stopped.

FTS5 lexical candidates complement cosine similarity. Phase 7 expanded candidate discovery, reranked shorter title-and-lead profiles and diversified results by source. The crawler now writes shorter overlapping chunks for new and changed pages. The benchmark snapshot kept its original chunks to isolate ranking effects. Local MiniLM avoids hosted embedding requests. NumPy supports installations where sqlite-vec is unavailable. Embedding caches use bounded numeric files with pickle loading disabled.

A question retrieves candidate excerpts. The model chooses supporting passages, and the API verifies the exact quoted text against the retrieved chunk before returning it with a citation. Unsupported questions abstain and can create expert-review items. A private reviewer token gates correction approval. Only approved corrections are indexed.

Images are queued against source documents and described within a durable daily cap. Descriptions are cached by image content and model. Only 3 of 14,458 active-document image references have descriptions. The queue reports pending and deferred work separately, so an indexed page does not imply complete image coverage.

### Trade-offs

- Extractive answers make cited claims easier to audit and can be less conversational than a synthesis.
- Broader retrieval and profile reranking improve ranking quality and increase initial query latency.
- A complete document crawl covers all 1,719 mapped URLs. Some URLs share canonical content, and the image backlog remains separate.

<!-- pagebreak -->

## 3. Inbox and Meeting workflows

### Inbox Agent

```text
Email -> typed intent and risk -> Knowledge Brain search
      -> cited draft -> edit / reject / approve -> simulated send
      -> feedback and versioned guidance -> category autonomy gate
```

The classifier validates structured output and applies deterministic high-risk overrides. A reviewer can edit, reject or approve a draft, or write a manual reply. Feedback is persisted and updates versioned guidance. Fact or citation feedback adds a topic-match check before accepting a cited draft. A category earns autonomy after 20 consecutive qualifying drafts are human-approved, unchanged and simulated sent. Edits, rejection, corrections or grounding failures revoke eligibility. High-risk mail always needs a human decision.

### Meeting Intelligence

```text
Ordered transcripts -> checkpointed overlapping chunks
  -> evidenced requirements -> clarification and capability checks
  -> tasks, dependencies and estimated hours -> priced proposal
  -> approval -> simulated delivery
Follow-up -> prior scope version -> scope diff -> additional quotation
```

The workflow records source offsets and carries context between chunks. Specialized stages extract requirements, surface clarification questions, check documented capability through Knowledge Brain, estimate tasks and assemble proposals. Unknown or partially supported capability is budgeted as discovery. Pricing uses configured hourly rates and is calculated in code. Saved proposals retain their price and scope version.

Follow-ups retain the prior scope and identify new, changed, removed and excluded items. Additional quotations price new or changed work. Only the current proposal can be approved for delivery. Review and delivery checks use a private token and a simulated delivery log. Job leases and checkpoints allow a paused workflow to resume without redoing saved stages.

<!-- pagebreak -->

## 4. Models, safeguards and limits

| Component | Choice and rationale |
| --- | --- |
| Embeddings | Local all-MiniLM-L6-v2 for semantic matching without hosted embedding spend |
| Hosted generation | Gemini 3.5 Flash-Lite is the temporary provider for grounded answers, Inbox, Meeting and vision. Earlier probes verified structured output and image description |
| Claude integration | Claude Haiku 4.5 is wired through the shared adapter. A completed live generation remains unverified |
| Comparative evaluation | NVIDIA Nemotron 3 Ultra is the explicit comparison model. Quota and budget checks gate the larger comparison |

The providers return structured data for validation. Quotas are checked at request boundaries, and Meeting preserves completed checkpoints when processing pauses. Untrusted transcripts, email bodies and retrieved passages are treated as data. Reviewer tokens and model keys remain local. Request logs and evaluation evidence exclude credentials. Approval retries cannot count twice or create a second simulated delivery.

### Current limitations and next improvements

- The held-out retrieval benchmark reached **22/24 Recall@5**, short of the **95%** target. The next iteration needs procedures and vocabulary that help both overview and article retrieval, with new labels for validation after any tuning. Profile caching can reduce repeated query costs.
- Full live model comparisons, provider-level quality scores and a live feedback result remain unmeasured. The comparison preflight blocked the planned live sweep.
- The image queue needs further budgeted processing. Daily scheduling and removed-content exclusion have controlled-test coverage. A completed scheduled public-source cycle is still outstanding.
- Meeting scenarios and browser fixtures were synthetic. Live recordings and resulting workflow outputs remain unverified. The reviewer workflow demonstrates simulated delivery.

See [EVALS.md](EVALS.md) for datasets, timings, costs and reproducibility, and [SUBMISSION_CHECKLIST.md](SUBMISSION_CHECKLIST.md) for evidence status.
