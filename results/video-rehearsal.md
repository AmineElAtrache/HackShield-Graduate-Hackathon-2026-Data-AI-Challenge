# VeriClaim demo rehearsal · 10 December 2026

The short cut can show the French date conflict and the fraud-review case. For the €1,550 approval, use the labeled replay of the synthetic photo. With live vision, the same photo left the repair scope unresolved and the claim went to human review. The Darija date-conflict recording also missed its intended demonstration in this run.

## Live voice runs

Each upload to the local claims API contained `CLM-SYN-001`, the clear synthetic WebP, its live ML2/Qwen analysis, the native estimate PDF and one WAV. Meta's Muse Voice Transcribe processed the synthetic audio. Decisions used the deterministic profile and a separate verifier process. All six receipts verified, all six original audio attachments were retrievable byte for byte, and all six claims withheld payment. The expected voice conflicts are defined in the [fixture manifest](../demo/audio/scripts.json).

| Language and note | What the app extracted from speech | Voice check | Saved run ID |
| --- | --- | --- | --- |
| French, consistent | 17 November 2026, €1,850, collision | Matched. No conflict. | `a7c8e817132c49b1a16b8998ca273851` |
| French, date conflict | 9 November 2026 against 17 November on the form | Matched. Date conflict. | `c76d84e7713e4dd180f7e43382bccff9` |
| French, amount conflict | €3,400 against €1,850 on the form | Matched. Amount conflict. | `c9a18696d718467ca93b349f4172d688` |
| French, no collision | The claimant said there was no collision | Matched. Event conflict. | `d61114126ac14c1fb410ba45d9e535bd` |
| Moroccan Arabic, consistent | A second reading confirmed 17 November 2026. A reading of 150 dirhams remained unconfirmed. | Matched. No conflict. | `5a8c0989eb804d0e8c5de9ce36a26f8f` |
| Moroccan Arabic, date conflict | The transcript lost the day and yielded €50 from a recording scripted as €1,850. | Missed. The app flagged an amount conflict. The expected conflict was 9 November against 17 November. | `4a2ada864b92409ca6af8d34f722be74` |

Voice conflict labels matched on **5/6 recordings** (French 4/4, Darija 1/2). Whole-claim routes matched the fixture expectations on **4/6**. Both consistent notes went to review because of the photo. The Darija conflict note reached the expected route for a different reason. A verified receipt confirms the decision computed from the extracted evidence. Transcription accuracy is measured separately.

For comparison, a second set of uploads reused these speech results locally and swapped in the checked-in replay photo analysis. All six **routes** then matched the fixture expectations. Both consistent notes produced €1,550, including the Darija note in run `78a23b3e8e63400d908cf1bce17ff39f`. The Darija date-conflict note retained its incorrect amount flag in run `3d725d5d7c954c2f898dbacb39abc55a`. In the browser, all five playback controls across the two live Darija claims played the corresponding timestamped turns (three consistent, two conflicting).

## Photo, estimate and review

- **T03–T07.** ML2 detected five regions on the RTX 4060. Qwen supplied two descriptions for each of two regions. The exporter omitted all four ambiguous descriptions, leaving zero linked semantic observations. The PDF supplied €1,850 at page 1, line 8. The live photo left the repair scope unconfirmed. Reusing the French consistent transcript locally with the [replay vision JSON](../demo/vision-replay.json) gave a verified €1,550 under C-01 and C-05 in run `a54b059fe7f34605bfbd4e8673899d2c`. These runs exercised hosted speech recognition only. An accepted Muse **decision proposal** for T06 still needs its own recorded run.
- **T09 and T16.** CLM-SYN-003 showed the estimate-date and amount conflicts, risk 0.60, C-04 fraud review and no payout. CLM-SYN-002 went to C-03 human review for a missing estimate. CLM-SYN-004 received a C-02 mechanical-failure exclusion.
- **T10–T13.** The low-quality photo went to human review. The mismatched photo and sidecar returned HTTP 422 with `vision_image_mismatch`. The API saved the review reason and time. Uploading the corrected estimate created a linked child run and preserved the original.
- **Browser walkthrough.** Headless Edge opened the dashboard, evaluated CLM-SYN-003, displayed its 0.60 risk score, saved a review reason through the queue and opened the benchmark's clause-retrieval table. On both saved Arabic claims, each of the five photo regions linked to its detector details. Edge decoded both WAVs and advanced through all five turn controls. Audio quality was not assessed by a human listener.

## Regression checks

From the repository root, `python -m pytest -q tests/api/test_voice_notes.py -k demo_upload` replays the six full uploads offline. It uses the checked-in WAVs, PDF and photo with the replay vision result and scripted transcripts. The full Python suite passed **254 tests and 10 subtests**, including scanned-PDF OCR with the workstation's Tesseract runtime. The Next.js production build and TypeScript check passed.
