# VeriClaim · five-minute walkthrough for Amine and Mounim

Before starting the timer, open the clear synthetic photo and estimate case, the French date-conflict voice note on `CLM-SYN-001`, the fraud case `CLM-SYN-003`, and the Benchmark page. For the voice note use a saved verified run or upload `vn-001-date-conflict-fr.wav` with the full hybrid profile. Confirm the saved route and play the transcript turn before the rehearsal. Use the offline video if the app is unavailable. It shows the two photo and estimate cases. The voice-note report and bundled WAV provide a separate fallback. [Upload files and setup](../SETUP.md#replay-photo-and-pdf-together-on-a-cpu) · [Full hybrid profile](../SETUP.md#full-hybrid-profile) · [French date-conflict WAV](../demo/audio/vn-001-date-conflict-fr.wav) · [Saved voice-note results](hybrid-voice-notes-retry.json) · [Offline video](../demo/synthetic-replay.webm)

| Time | Presenter | Show and explain |
| --- | --- | --- |
| 0:00–0:55 | Amine | Open the clear synthetic case. Click the estimate total and clauses C-01 and C-05. The repair estimate is €1,850, the deductible is €300 and the verified payment is €1,550. |
| 0:55–1:45 | Mounim | Click the two regions in the clear photo. Explain the hand-authored replay annotations and the photo hash check. ML2 missed 181 of 294 labeled damage instances on the protected photos. An empty overlay can miss damage. |
| 1:45–2:35 | Amine | Open the verification receipt and draft letter. Explain the local decision check. On the 40-case matrix, the verifier accepted 5 local Qwen proposals and 28 from the hybrid profile. Each profile still matched all 40 expected final decisions. |
| 2:35–3:30 | Mounim | Open the saved French date conflict and play its timestamped turn. The note says 9 November and the form says 17 November. The claim went to human review under C-03 and payment was withheld. The €1,850 estimate remained evidence and the fraud score stayed at 0. |
| 3:30–4:20 | Amine | Open `CLM-SYN-003` and drill down to C-04. Show the two repair-packet contradictions and the risk index of 0.60. Explain why the case goes to fraud review and payment is withheld. |
| 4:20–5:00 | Both | Show hybrid Recall@5 of 0.708 on 42 queries. Amine explains the fallback to starter clauses on 3 of 4 public claims. Mounim explains the Darija failure. The 9 November recording reached human review, but Muse lost the date and reported €50, so the system saved an amount conflict. |

The three profiles each matched 4 of 4 public claims and 40 of 40 synthetic matrix claims. Hybrid had a matrix p95 of 32.073 s and the trace had no total hosted fee. On the six voice notes, 6 of 6 routes and 5 of 6 conflict codes matched, with 9 of 9 turns played. Muse Wonder 1.0 and Muse Voice Transcribe are hosted services. The tests sent only synthetic inputs. [Claim metrics and limitations](REPORT.md)

For a private rehearsal with permission, Mounim's workstation holds a real-photo capture with three ML2 regions and two Qwen crop observations. It remains in human review. For the portable walkthrough use the bundled synthetic photo. If asked about correcting evidence, open the saved before-and-after review from the earlier rehearsal. [Vision measurements](../eval/vision/results/STATUS.md) · [Saved correction check](release-smoke.json)

The joint rehearsal closes when both presenters run their sections, each explains one observed failure, and the team records the elapsed time and any issue to fix before submission.
