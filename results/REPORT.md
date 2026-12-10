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

The sample consists of public development fixtures and paired variants. Citation counts measure ID resolution and required clause presence. This run made zero hosted model calls.

## Local model and deterministic baseline

Both profiles received identical fixture inputs. The assisted API sent normalized evidence to local Qwen3.5:4b and independently verified the proposed payout, route and citations. Both profiles used the separate verifier process for this timing comparison. The table counts a final decision after fallback as a final decision. Proposal acceptance counts only actual accepted model outputs.

| Cohort | Final decision, route and payout matched, each profile | Unsafe / automatic, each profile | Assisted proposals accepted | Contract assessments grounded | Baseline / assisted p95 |
| --- | --- | --- | --- | --- | --- |
| Four public organizer claims | 4/4 | 0/2 | 1/4 | 2/4 | 0.26 / 4.22 s |
| Single-author scenario matrix | 40/40 | 0/12 | 6/40 | 8/40 | 0.24 / 4.19 s |

The scenario matrix used ten templates with four parameter variations each. It covers an eligible collision, a loss below the deductible, mechanical exclusion, missing estimate, partial scope, mismatched side, expired coverage, a date conflict, an amount conflict and both contradictions together. The labels were written and hashed before scoring and kept outside both API data roots. One author generated the scenarios and their expected results. Independent claim-level validation remains open. Times include posting the claim and fetching its saved decision. The model added latency and did not improve final accuracy on either cohort. Both runs used local hardware with zero hosted fees. [Aggregate counts, confusion matrices, timings, model and report hashes](claim-comparison.json)

The separate vision benchmark includes the matched full-packet single-model comparison on four public claims and the 100-photo protected detector evaluation. [Vision benchmark](../eval/vision/results/STATUS.md)

### Docker release comparison

The same frozen labels and claim inputs were scored a second time. Both APIs used a fresh offline verification container for each decision. The assisted API also started a separate evidence-only proposal container per claim and called Qwen3.5:4b through its local chat relay. Qwen's measured GPU allocation during the run was 3,140,495,604 bytes on the laptop RTX 4060. No hosted calls were made.

| Cohort | Final decision, route and payout matched, each profile | Unsafe / automatic, each profile | Proposals accepted | Baseline p50 / p95 | Assisted p50 / p95 |
| --- | --- | --- | --- | --- | --- |
| Four public claims | 4/4 | 0/2 | 1/4 | 0.58 / 0.65 s | 12.54 / 17.50 s |
| Single-author scenario matrix | 40/40 | 0/12 | 6/40 | 0.63 / 0.98 s | 12.18 / 13.77 s |

Across the 40 scenarios the gate rejected 34 model proposals and produced verified fallback decisions. The contract check accepted eight assessments. Starting the isolated workers increased latency, with the same final outcomes as the earlier process run. The unsafe count uses expected route, disposition, payout, risk, citation resolution and required clauses. Independent semantic review of every citation remains open. The scenario generator reproduced all 80 files of the original diagnostic, including its separate label file, byte for byte on Windows. [Both comparison runs](claim-comparison.json) · [Scenario generator](../eval/claims/scenario_matrix.py)

**Live acceptance.** On the synthetic semantic estimate, the local text model validated document spans, grounded the contract and submitted a verified €1,550 proposal with the offline Docker verifier. The review case with the real frozen photo retained three regions and two crop observations. Its document validated, the text model's clauses and proposal failed verification, and the final verified decision routed to human review with no payout. The fresh Docker baseline run reproduced the public fixture outcomes. [Recorded acceptance outcomes](release-smoke.json)

**Isolated proposal acceptance.** With both Docker workers enabled, replay produced a verified €1,550 payout in 22.81 s. The low-quality photo went to human review with no payout in 12.84 s. The semantic estimate passed all three model-stage checks in 16.30 s. These are individual API timings with container startup. The proposal worker used a read-only root filesystem as UID 65532, with only loopback networking and a read-only mount for its chat relay socket. It received the typed projection on stdin. The offline verifier ran separately. [Case IDs and checks](release-smoke.json) · [Run instructions](../SETUP.md#run-the-isolated-local-proposer-and-verifier)

**Final rehearsal.** A fresh Windows installation from the committed source passed 130 Python tests and 10 subtests, including scanned-PDF OCR. The production web build and TypeScript check passed. A repeat of the three Docker smoke cases persisted provider, worker, token counts, duration and local provider fees for every attempted model call. The low-quality case recorded the verifier rejection reason `invalid_citations`. In Edge the presenter opened all three real-photo regions, inspected the three model calls on the accepted estimate, and replaced a PDF from the review screen. Both versions remained accessible and the inadequate photo still required human review. [Saved checks and linked run IDs](release-smoke.json)

**Release scope.** Mounim exercised both roles on one workstation. Independent review of the protected labels, a second-machine run and the organizer receipt remain open. Hosted routing has transport-stub tests only. All measured inference ran locally. The private browser recording includes the three-region real photo and stays on the workstation with the restricted assets. [Five-minute presenter notes](DEMO.md)
