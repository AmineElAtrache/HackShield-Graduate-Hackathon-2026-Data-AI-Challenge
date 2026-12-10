# Moroccan Darija speech samples

These eight synthetic WAVs pair a driver's declaration with a proposed spoken response for each VeriClaim auto claim. Both roles use the same synthetic Moroccan voice. Each file contains one utterance in mono, 16-bit PCM at 24,000 Hz for the voice-note upload API. [Transcripts and English meanings](transcripts.json) · [Source claims](../../data/synthetic-dataset/claims.json)

| Claim | Driver statement | Spoken response | Listen for |
| --- | --- | --- | --- |
| CLM-SYN-001 | [Parking collision](001-claimant.wav) | [Payment explanation](001-assistant.wav) | The driver says €1,850. The response distinguishes the €300 deductible from the €1,550 payout. |
| CLM-SYN-002 | [Front impact](002-claimant.wav) | [Missing estimate](002-assistant.wav) | The driver sent a photo. The response asks for the repair estimate. |
| CLM-SYN-003 | [Date and amount declared](003-claimant.wav) | [Conflicting evidence](003-assistant.wav) | The driver says 25 November and €9,800. The response explains the review without accusing the driver. |
| CLM-SYN-004 | [Engine failure](004-claimant.wav) | [Coverage explanation](004-assistant.wav) | The driver's negation rules out a collision. That distinction changes coverage. |

For a TTS test, give your voice engine an assistant `text` entry and compare the playback with the reference WAV. For a transcription test, select the matching claim in the intake UI, attach its **claimant** WAV as a voice note, then compare the transcript with the driver's words. Hosted transcription requires the authorized audio profile. The assistant clips demonstrate spoken replies and should be played separately from the evidence submitted by the driver. The WAV format, duration and signal levels were checked locally. A Darija speaker can assess pronunciation using the transcripts. [Voice-note setup](../../SETUP.md)

## Moroccan claim vocabulary

The four additional samples below use Moroccan claim vocabulary and dirhams. They are separate from the six frozen voice-note routing tests. The synthetic claim forms use EUR. A spoken MAD amount retains its currency in the evidence panel. [Scripts and English meanings](vocabulary.json)

| Listen | Words and amounts |
|---|---|
| [Parking accident and estimate](vocabulary/ma-parking-estimate.wav) | كسيدة، الباركينغ، الباب اللي فاليسر، الكاراج، الدوفي. The speaker says 17 November 2026 and 1,500 dirhams. |
| [Accident report and photos](vocabulary/ma-report-and-photo.wav) | الكونسطا، البيبان، البارشوك، التصاور، التأمين. The estimate is still pending. |
| [Quote and final invoice](vocabulary/ma-repair-invoice.wav) | الگاراژ، الفاتورة، الفرانشيز، يعوضوني. The original quote is 3,000 dirhams and the invoice is 3,400. |
| [Breakdown and towing](vocabulary/ma-engine-breakdown.wav) | الموطور حبس، ما ضربت والو، ما كانت حتى شي كسيدة، الديباناج. Roadside assistance cost 250 dirhams. |

Use the generator with `--vocabulary` to recreate these four WAVs in a separate directory. These examples cover the project's claim situations. Pronunciation, regional variants and spontaneous speech still need a native-speaker check.

## Regenerate locally

The samples use Piper 1.4.2 and maromoya's `ary_MA-darija_m1-medium-v2` voice, revision `9fa37c6`. The publisher lists the voice under CC BY 4.0. Download the ONNX file and its matching `.onnx.json` into the same directory. The downloaded model has SHA-256 `c73cc15a9c34746c8a17347a5e8a6fb03ba4f7f0681c34c36d3a42eb7279778b`. [Voice and configuration](https://huggingface.co/maromoya/piper-darija/tree/9fa37c6) · [Attribution license](https://creativecommons.org/licenses/by/4.0/)

From the project root, substitute the local path to the downloaded voice. The generator uses the vowel marks in the Darija transcripts.

```powershell
uv run --no-project --python 3.12 --with piper-tts==1.4.2 python demo/darija/generate.py "C:/models/ary_MA-darija_m1-medium-v2.onnx" data/raw/darija-generated
```
