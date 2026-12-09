# Public fixture benchmark

The deterministic evaluator matched all four organizer outcomes through the offline Docker verifier. It also sent three deliberately degraded claims to human review with no payout.

| Measured outcome | Organizer fixtures | Perturbations |
| --- | ---: | ---: |
| Completed | 4/4 | 3/3 |
| Decision and route matched | 4/4 | 3/3 |
| Automatic outcomes | 2/4 | 0/3 |
| Unsafe automatic outcomes | 0/2 automatic | No automatic outcomes |
| Resolved citation references | 29/29 | 16/16 |
| Required policy clauses present | 6/6 | 3/3 |
| Mean latency | 1,238 ms | 1,411 ms |
| Empirical p95 latency | 1,314 ms | 1,766 ms |

`CLM-SYN-001` produced **€1,550**. `CLM-SYN-003` retained its **0.60** score and was routed to fraud review by the `C-04` mandatory trigger. Removing or corrupting the estimate for `001` led to ordinary review. Neutralizing the amount contradiction in `003` left the **0.32** date signal and also led to ordinary review.

## Reproduce the run

From the repository root on a machine with Docker running.

```powershell
docker compose -f compose.verifier.yaml build verifier
uv run --locked python -m src.vericlaim.evaluate --verifier container --output results/common.json --example-output results/example-decision.json
```

The evaluator reads the supplied cases, prepares structured snapshots, verifies each decision in a fresh offline container and compares the published result with the labels. Perturbations use isolated temporary copies of the fixture data. The benchmark times include local fixture evaluation and worker startup. With these sample sizes, the nearest-rank p95 is the slowest observed run. The output includes per-case results and verification receipts. [Raw results](common.json) · [Example decision](example-decision.json)

The sample consists of public development fixtures and paired variants. Citation counts measure ID resolution and required clause presence. Live model inference, a protected test split, and a matched single-model comparison still need measurement. This run made zero hosted model calls.
