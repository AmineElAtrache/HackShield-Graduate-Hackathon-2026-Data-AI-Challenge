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

**Local release rehearsal.** A fresh Windows installation from the committed source passed 130 Python tests and 10 subtests, including scanned-PDF OCR. The production web build and TypeScript check passed. A repeat of the three Docker smoke cases persisted provider, worker, token counts, duration and local provider fees for every attempted model call. The low-quality case recorded the verifier rejection reason `invalid_citations`. In Edge the presenter opened all three real-photo regions, inspected the three model calls on the accepted estimate, and replaced a PDF from the review screen. Both versions remained accessible and the inadequate photo still required human review. [Saved checks and linked run IDs](release-smoke.json)

## Hybrid workstation rerun

The three profiles evaluated the same synthetic claim inputs with identical verification in separate local processes. Muse Wonder 1.0 and Muse Voice Transcribe are hosted services. Only synthetic case data and synthetic recordings were used with them. Muse Wonder received normalized claim evidence and approved clauses. Muse Voice Transcribe received the WAV files in the voice-note test. In a separate container rehearsal, Qwen and Muse each produced verified proposals on 2 of 3 cases and matched the expected route on 3 of 3. [Profile settings](../SETUP.md#full-hybrid-profile) · [Container rehearsals](hybrid-workstation.json)

| Cohort | Profile | Decision, route and payout matched | Unsafe automatic | Verified proposals | Provider calls | p50 / p95 | Estimated provider fees |
| --- | --- | ---: | ---: | ---: | --- | ---: | --- |
| Public | Deterministic | 4/4 | 0/2 | 0 attempted | 0 | 0.129 / 0.133 s | $0 |
| Public | Local Qwen | 4/4 | 0/2 | 1/4 | Ollama 8 successful | 4.560 / 11.106 s | $0 |
| Public | Hybrid Muse | 4/4 | 0/2 | 4/4 | Meta 8 successful | 8.965 / 22.228 s | Unpriced, 0/8 calls with recorded cost |
| Matrix | Deterministic | 40/40 | 0/12 | 0 attempted | 0 | 0.129 / 0.157 s | $0 |
| Matrix | Local Qwen | 40/40 | 0/12 | 5/40 | Ollama 80 successful | 4.460 / 4.781 s | $0 |
| Matrix | Hybrid Muse | 40/40 | 0/12 | 28/40 | Meta 79 successful, 1 timeout, Ollama 1 successful fallback | 12.354 / 32.073 s | Unpriced, 1/81 calls with recorded cost |

Latency covers claim upload through saved-decision readback. Local provider fees exclude electricity and hardware. The comparison measures the hosted profile with fallback and the deterministic verifier. Across the public cohort the hybrid profile reverted to the five starter clauses on 3 of 4 claims. It also reverted on 32 of 40 matrix claims. The earlier local comparison accepted 6 of 40 Qwen proposals. The hybrid rerun's local Qwen arm accepted 5 of 40. The 40 matrix labels come from one author across ten templates. [Commands, per-profile call counts and exact timings](hybrid-profile-comparison.json)

### Voice-note routing

The six frozen text-to-speech WAVs used synthetic claim `CLM-SYN-001`. All 6 saved decisions had verified receipts and the expected route. The route and conflict code both matched on 5 of 6. Edge played all 9 returned transcript turns. Cases routed to human review had no approved payment. The verified estimate stayed at €1,850 and the fraud score stayed at 0 in all 6 cases. [Saved runs, transcripts and playback checks](hybrid-voice-notes-retry.json)

| Note | Saved route | Saved conflict | Turns played | Transcription observation |
| --- | --- | --- | ---: | --- |
| French consistent | Automatic | None | 2/2 | Recovered 17 November and €1,850. |
| French date conflict | Human review | Date | 1/1 | Recovered 9 November, against 17 November on the form. |
| French amount conflict | Human review | Amount | 1/1 | Recovered €3,400, against €1,850 on the form. |
| French collision denial | Human review | Event | 1/1 | Recovered the denial of a collision. |
| Darija consistent | Automatic | None | 2/2 | Recovered 17 November. The repair amount was unclear. |
| Darija date conflict | Human review | Amount, expected date | 2/2 | Lost 9 November and transcribed €50. The reviewer could play the flagged turn and save that the date was still unclear. |

On the Darija conflict case, the initial transcript omitted the date and the claim was approved for €1,550. That retry held payment and exposed the unclear date in the review panel. Reading the original script through the same extractor recovered 9 November and €1,850. The fact extractor uses patterns for French, Arabic and English dates, amounts and incident words. Voice testing used synthetic speech. [Initial run](hybrid-voice-notes.json) · [Retry and offline control](hybrid-voice-notes-retry.json)

The follow-up implementation corroborated 9 November 2026 on the unchanged Darija conflict WAV. The claim went to C-03 human review with `statement_date_conflict` and no approved payment. The unconfirmed €50 stayed attached to the original turn as transcription evidence. The final runs matched all routes and conflicts on 6 of 6 original notes and played all 10 displayed turns. A simulated provider timeout also produced a verified review decision with the original audio still available. These results cover the frozen synthetic recordings. Darija recognition on spontaneous speech remains unmeasured. [Follow-up verification](darija-release-check.json)

### Clause retrieval

All three methods reproduced the reference top-five rankings on 42 of 42 frozen queries against the 50-clause policy. Recall@5 averages the fraction of relevant clauses retrieved per query. The benchmark page displayed hybrid Recall@5 as 0.708 in Edge. The query builder was revised after the first measurement. The original task 7 walkthrough flagged that the page mislabeled the exhaustive 50-clause reference as the fallback. [Offline rerun and page check](hybrid-retrieval-check.json) · [Original solo demo checks](hybrid-demo-check.json)

The updated benchmark page describes the 50-clause evaluation reference and the five starter clauses used on a runtime retrieval miss. Edge confirmed the wording and still displayed Recall@5 of 0.708. [Follow-up browser check](darija-release-check.json)

| Method | Recall@5 | MRR@10 | Queries missing an expected exclusion in the top five |
| --- | ---: | ---: | ---: |
| BM25 | 0.7083 | 0.7477 | 2/14 |
| Multilingual E5-small | 0.6825 | 0.6433 | 3/14 |
| BM25 + E5 with reciprocal rank fusion | 0.7083 | 0.7093 | 2/14 |

**Open release checks.** A second reader still needs to review the 40 scenario labels, 42 retrieval labels and the protected vision annotations. ML2 missed 181 of 294 annotated instances on 100 protected photos. Prior exposure of the checkpoint to those images cannot be ruled out. The second-machine run, ML2 weight redistribution permission, VehiDE photo display rights, joint rehearsal and submission receipt remain open. [Vision measurements](../eval/vision/results/STATUS.md) · [Second-machine protocol](../eval/vision/B4_B5.md) · [Presenter notes](DEMO.md)
