# AI Tech Consultant

A local workspace for Brilliant Directories support and project scoping. Knowledge Brain indexes public product documentation and approved corrections. Inbox Agent classifies email, assesses risk and drafts cited replies. Meeting Intelligence turns transcripts into evidenced requirements, priced scope and versioned proposals. Email and proposal delivery are simulated.

## Set up and start

Use Windows PowerShell, Python 3.11 and a Node.js version accepted by the dashboard lockfile (20.19+ on Node 20 or 22.12+ on Node 22). Microsoft Edge is required for the browser regression suite. From the repository root, install dependencies once and start the workspace with one command.

```powershell
.\scripts\setup.ps1
.\scripts\start.ps1
```

Open [the local dashboard](http://127.0.0.1:5173). The launcher starts Knowledge Brain on 8001, Inbox Agent on 8002, Meeting Intelligence on 8003 and the dashboard on 5173. A clean installation starts with an empty knowledge corpus and seeded synthetic Inbox examples. The first ingestion or search may download uncached MiniLM weights. The separate `scripts/knowledge_crawler.py daily` process owns scheduled synchronization.

Setup creates an ignored `.env` from `.env.example`. For offline startup, leave provider keys blank and set the Anthropic, Gemini and NVIDIA request caps and `KB_VISION_DAILY_LIMIT` to zero. Use an already approved Gemini key and model for hosted workflows. Keep request caps within approved budgets. Set `KB_EXPERT_REVIEW_TOKEN` and `MI_REVIEW_TOKEN` in the local environment file, and export `IA_REVIEW_TOKEN` in the PowerShell session before launch. Use a Meeting token of at least 16 characters. Keep keys, tokens, recordings and transcripts outside Git.

## Architecture

```text
React dashboard -> Knowledge Brain API -> SQLite / FTS5 / MiniLM
                -> Inbox Agent API --------> Knowledge Brain search
                -> Meeting Intelligence --> Knowledge Brain search
```

The modules keep separate SQLite state. Gemini is the temporary hosted provider, Claude integration is retained, and NVIDIA is available for bounded comparisons.

## Verify and explore

Run `.\scripts\test.ps1` for regression and TypeScript checks. Run `npm run build` and `npm run test:e2e` from `dashboard`. See [design](DESIGN.md), [evaluations](EVALS.md), [demo script](DEMO_SCRIPT.md), and the [submission checklist](SUBMISSION_CHECKLIST.md).
