# AI development log

OpenCode assisted early development. Codex assisted later implementation, testing and documentation. The entries summarize the work supported by AI.

| Area | Work supported |
| --- | --- |
| Inbox | Draft with citations from the shared Knowledge Brain API. |
| Meeting Intelligence | Compare follow-up requirements against a saved version of project scope. |
| Dashboard | Exercise user journeys, failure cases and approval gates in the browser. |
| Evaluation | Preserve the original benchmark and add a separate article holdout. |
| Documentation | Distinguish live probes, synthetic evaluations and regression tests. |

## Rejected AI recommendation

Codex tried a broad hybrid candidate pool with greater weight on lexical coverage before settling the Phase 7 ranker. That candidate placed the labelled source in the top five on 15 of the 24 development questions, below the existing 19 of 24 baseline. Codex discarded the approach because source recall regressed. The later ranker used title-and-lead profiles and a navigational preference, and the frozen article holdout was used for final validation.
