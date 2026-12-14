# Evaluations

## 1. Local retrieval

The original 24 development labels were preserved. Phase 7 added 24 separately labelled article questions from a reproducibly shuffled set of indexed article titles. The article set was fixed before changing retrieval. The baseline and updated ranker ran against the same frozen SQLite snapshot, using local MiniLM and labelled source URIs. Recall@5 counts questions whose labelled source appears in the first five results. MRR@5 averages reciprocal ranks and assigns zero to misses.

| Set | Baseline Recall@5 | Updated Recall@5 | Baseline MRR@5 | Updated MRR@5 |
| --- | ---: | ---: | ---: | ---: |
| Original development | 19/24 (79.2%) | 20/24 (83.3%) | 0.4486 | 0.6611 |
| Independent article holdout | 21/24 (87.5%) | 22/24 (91.7%) | 0.6840 | 0.8472 |

| Median local latency | Baseline | Updated initial | Updated warm |
| --- | ---: | ---: | ---: |
| Development | 154.71 ms | 1,743.06 ms | Unmeasured |
| Holdout | 171.46 ms | 1,099.07 ms | 228.93 ms |

The 95% Recall@5 target remains unmet. Spreadsheet import, static page creation, sidebar configuration and text labels remained misses on the development benchmark. Image settings entered the top five. Article holdout cases `hold-01` and `hold-03` remained misses. Initial profile reranking adds latency. Forward chunking changes apply to new or changed pages, while this snapshot retains its original chunks.

### Reproduce

```powershell
python scripts/evaluate_knowledge.py --snapshot data/phase7-retrieval.db --reuse-snapshot
python scripts/evaluate_knowledge.py --snapshot data/phase7-retrieval.db --reuse-snapshot --cases data/eval_cases/phase7-retrieval-holdout.jsonl
```

The snapshot is local and excluded from Git. Match its SHA-256 to [the saved evidence](data/eval_cases/phase7-evidence.json) before comparing numbers. Use `--legacy-module` with `routes_search.py` from the commit titled “Complete Phase 6 enterprise dashboard and integration” for the baseline. A fresh crawl produces a different evaluation corpus.

<!-- pagebreak -->

## 2. Synthetic evaluations and regression tests

### What the controlled tests measure

| Test | Cases and result | Interpretation |
| --- | --- | --- |
| Extractive answer certification | 20/20 expected answer or abstention outcomes, 15/15 citation checks | Predetermined evidence tests the application certifier |
| Deterministic scope replay | 20/20 expected actions | Labelled scope decisions test comparison logic |
| Inbox feedback ablation | 20 identical mocked selections per variant | Correct drafts held at 10. Off-topic drafts went from 10 to 0, with 10 new abstentions |

The Inbox ablation fixes provider outputs and changes one local feedback guard. It measures the guard's effect, so provider-level quality improvement remains unknown. The fixture replay tests certification and scope logic. It leaves live answer correctness, intent accuracy, draft quality and extraction accuracy unmeasured.

Inbox regression uses 52 seeded synthetic emails and 22 independently labelled intent/risk cases. Meeting tests cover three synthetic scenarios, including a follow-up. Phase 5 added 26 separately labelled cases spanning source evidence, scope changes, estimates and approval rules, including the one case designated for a live extraction probe. Phase 7 includes a separate 20-case synthetic task set for answer, draft and meeting comparison.

### Regression evidence

Phase 8-A passed 106 Python tests, 37 Inbox tests, five Edge journeys and all three TypeScript checks. The dashboard production build succeeded. A mocked vision fixture initially inherited the zero-request cap, so it was given an explicit synthetic allowance and the full regression launcher passed on rerun.

Phase 7 also passed 106 Python tests, 37 Inbox tests, all three TypeScript checks, dashboard lint, the production build and five Edge browser journeys. Cases cover injection and unsupported questions, malformed data, provider failure, unauthorized access, autonomy activation and revocation, high-risk human review, and the proposal approval gate. The browser suite exercises real local APIs with synthetic adapters. The dashboard dependency audit reported zero advisories at that checkpoint.

Run `python scripts/evaluate_phase7_replay.py` from the repository root. Run `node --import tsx src/evaluate-feedback.ts` from `modules/inbox-agent`. The fixture labels and scored outputs are saved in `data/eval_cases/`. Run `.\scripts\test.ps1` and the dashboard commands in [README.md](README.md) to repeat the regression checks.

<!-- pagebreak -->

## 3. Live provider evidence and gaps

The controlled live probes used synthetic inputs sent to the named hosted providers. Each row is one request. These samples exercise the named task and cannot establish overall model quality. Costs are estimates. No provider charge was verified.

| Probe | Provider | Client latency | Estimated USD |
| --- | --- | ---: | ---: |
| Phase 4 intent and risk | Gemini | 1,046 ms | $0.0002631 |
| Phase 4 intent and risk | NVIDIA | 5,525 ms | $0.000619 |
| Phase 5 extraction | Gemini | 693 ms | $0.0002805 |
| Phase 5 extraction | NVIDIA | 16,694 ms | $0.001210 |
| Phase 6 intent and risk | Gemini | 1,037 ms | $0.000062 |
| Phase 6 intent and risk | NVIDIA | 4,013 ms | $0.000388 |

Both providers matched the labels in each pair. Gemini returned faster and had the lower estimated cost in these six observations. The meeting probe scored requirement extraction on one designated case. The two Inbox probes scored intent and risk on one case each. No paired live answer, citation, draft-quality or feedback-ablation comparison was recorded. Gemini estimates use the recorded reference token rates. NVIDIA estimates use the repository heuristic. The planned **20 live cases per task per provider** were not run. Preflight blocked the planned comparison. The Claude probe produced no completed generation in 528 ms. Structured output was skipped, so Claude quality and cost remain unavailable.

### Crawler and image coverage

- **Live crawl** 1,719 of 1,719 URLs checkpointed with zero failures. A retry recognized six exact duplicates while preserving canonical records.
- **Live vision** Phase 7 added two Gemini descriptions under the existing daily limit, ending with **3 of 14,458 described**, **14,453 pending** and **2 deferred**. The UTC ledger reached **3/3 attempts**. Image provider charges were unverified.
- **Daily synchronization** A controlled clock and mocked HTTP verified incremental checkpoints and exclusion of removed content. Phase 8-A found no recorded sync run or web sync checkpoint. The worker was stopped.

The guarded live-runner entry point is `scripts/evaluate_phase7_models.py`. It requires an authorized quota evidence file and sufficient caps before making requests. See [the development report](DEVELOPMENT_STATUS.md) for provider caveats and detailed verification history.
