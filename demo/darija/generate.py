"""Generate VeriClaim's synthetic Darija fixtures with a local Piper voice."""

import argparse
import json
import wave
from pathlib import Path

import numpy as np
from piper import PiperVoice, SynthesisConfig


WAV_RATE = 24_000


def resample_for_upload(pcm, source_rate):
    """Interpolate the 22.05 kHz Darija voice onto the API's 24 kHz time grid."""
    count = round(len(pcm) * WAV_RATE / source_rate)
    positions = np.arange(count) * source_rate / WAV_RATE
    return np.interp(positions, np.arange(len(pcm)), pcm).round().astype("<i2")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, help="Local Darija ONNX model, beside its .onnx.json")
    parser.add_argument("output", type=Path, help="Directory for generated WAV files")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--voice-notes", action="store_true", help="Read the two ar-MA intake scripts in demo/audio")
    group.add_argument("--vocabulary", action="store_true", help="Read the Moroccan claim vocabulary examples")
    args = parser.parse_args()
    if args.voice_notes:
        manifest = Path(__file__).resolve().parents[1] / "audio" / "scripts.json"
        samples = [s for s in json.loads(manifest.read_text(encoding="utf-8")) if s["language"] == "ar-MA"]
    else:
        manifest = Path(__file__).with_name("vocabulary.json" if args.vocabulary else "transcripts.json")
        samples = json.loads(manifest.read_text(encoding="utf-8"))["samples"]
    voice = PiperVoice.load(args.model)
    # The transcripts supply dialect vowels directly.
    voice.use_tashkeel = False
    settings = SynthesisConfig(volume=0.90)
    args.output.mkdir(parents=True, exist_ok=True)
    for sample in samples:
        with wave.open(str(args.output / sample["file"]), "wb") as wav:
            wav.setparams((1, 2, WAV_RATE, 0, "NONE", "not compressed"))
            for index, chunk in enumerate(voice.synthesize(sample["text"], syn_config=settings)):
                if index:
                    wav.writeframes(bytes(round(0.20 * WAV_RATE) * 2))
                wav.writeframes(resample_for_upload(chunk.audio_int16_array, chunk.sample_rate).tobytes())


if __name__ == "__main__":
    main()
