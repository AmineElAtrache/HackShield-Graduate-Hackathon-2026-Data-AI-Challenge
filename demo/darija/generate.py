"""Generate the eight VeriClaim speech fixtures with a local Piper voice."""

import argparse
import json
import wave
from pathlib import Path

from piper import PiperVoice, SynthesisConfig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, help="Local Darija ONNX model, beside its .onnx.json")
    parser.add_argument("output", type=Path, help="Directory for generated WAV files")
    args = parser.parse_args()
    samples = json.loads(Path(__file__).with_name("transcripts.json").read_text(encoding="utf-8"))
    voice = PiperVoice.load(args.model)
    # The transcripts supply dialect vowels directly.
    voice.use_tashkeel = False
    settings = SynthesisConfig(volume=0.90)
    args.output.mkdir(parents=True, exist_ok=True)
    for sample in samples["samples"]:
        with wave.open(str(args.output / sample["file"]), "wb") as wav:
            wav.setparams((1, 2, voice.config.sample_rate, 0, "NONE", "not compressed"))
            for index, chunk in enumerate(voice.synthesize(sample["text"], syn_config=settings)):
                if index:
                    wav.writeframes(bytes(round(0.20 * chunk.sample_rate) * 2))
                wav.writeframes(chunk.audio_int16_bytes)


if __name__ == "__main__":
    main()
