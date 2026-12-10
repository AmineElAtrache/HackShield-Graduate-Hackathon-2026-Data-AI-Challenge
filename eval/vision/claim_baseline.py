"""Local development-only matched fixture comparison and scanned-estimate check."""
import base64
import hashlib
import io
import json
import sys
import time
import urllib.request
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.vericlaim.pipeline import evaluate_claim
from src.vericlaim.specialists.vision.observations import structured_reply

DATA = ROOT / "data"
PACK = DATA / "synthetic-dataset"
MODEL = "qwen3-vl:4b"
HOST = "http://127.0.0.1:11435"


def load(name):
    return json.loads((PACK / name).read_text(encoding="utf-8"))


def ask(prompt, fields, images=()):
    schema = {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}
    started = time.perf_counter()
    try:
        media = [base64.b64encode(image).decode("ascii") for image in images]
        result = {"output": structured_reply(prompt, schema, media, MODEL, 11435)}
    except (OSError, ValueError, KeyError) as exc:
        result = {"error": str(exc)[:180]}
    return {**result, "seconds": round(time.perf_counter() - started, 3)}


def scanned_page(text):
    image = Image.new("RGB", (850, 290), "white")
    font = ImageFont.truetype("arial.ttf", 22)
    ImageDraw.Draw(image).multiline_text((20, 20), text, fill="black", font=font, spacing=8)
    stream = io.BytesIO()
    image.save(stream, format="PDF")
    with pymupdf.open(stream=stream.getvalue(), filetype="pdf") as doc:
        assert not doc[0].get_text().strip()
        return doc[0].get_pixmap().tobytes("png")


def main():
    synthetic = DATA / "sample-claim"
    estimate = (synthetic / "repair-estimate.txt").read_text(encoding="utf-8")
    fields = {"reference": {"type": "string"}, "date": {"type": "string"}, "total_eur": {"type": "integer"}}
    scan = ask("Read the printed estimate reference, ISO date and total including tax.", fields, [scanned_page(estimate)])
    scan["exact_match"] = scan.get("output") == {"reference": "DEV-001", "date": "2026-11-18", "total_eur": 1850}
    policies = {p["policy_id"]: p for p in load("policies.json")}
    clauses = (PACK / "contracts/auto-policy-synthetic.md").read_text(encoding="utf-8")
    outcomes = {"decision": ["covered", "undetermined", "not_covered"],
                "route": ["automatic", "human_review", "fraud_review"], "fraud_risk": ["low", "unknown", "high"]}
    fields = {k: {"type": "string", "enum": values} for k, values in outcomes.items()}
    fields["citations"] = {"type": "array", "items": {"type": "string"}}
    instruction = "Apply the supplied insurance policy to the synthetic case. Cite relevant clause IDs. "
    gold = {c["claim_id"]: c for c in load("expected-results.json")}
    with urllib.request.urlopen(HOST + "/api/tags", timeout=10) as response:
        revision = next(m["digest"] for m in json.load(response)["models"] if m["name"] == MODEL)
    report = {"model": MODEL, "digest": revision, "protocol_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "split": "public synthetic development fixtures", "scan": scan, "cases": []}
    for claim in load("claims.json"):
        key = claim["claim_id"]
        fixture = evaluate_claim(DATA, key)
        row = {"claim_id": key, "fixture": {"output": fixture["decision"]}}
        packet = {"claim": claim, "policy": policies[claim["policy_id"]], "clauses": clauses, "attachments": []}
        images = []
        for ref in claim["attachments"]:
            path = PACK / ref
            packet["attachments"].append(path.read_text(encoding="utf-8"))
            if path.suffix == ".svg":
                with pymupdf.open(path) as doc:
                    images.append(doc[0].get_pixmap(matrix=pymupdf.Matrix(.5, .5)).tobytes("png"))
        row["single_model"] = ask(instruction + json.dumps(packet), fields, images)
        row["evidence_only"] = ask(instruction + json.dumps(fixture["evidence_store"]["evidences"]), fields)
        expected = gold[key]
        for profile in ("single_model", "evidence_only", "fixture"):
            result = row[profile]
            output = result.get("output", {})
            result["matches"] = {k: output.get(k) == expected[k if k != "decision" else "coverage_decision"]
                                 for k in outcomes}
            result["matches"]["citations"] = set(expected["required_citations"]) <= set(output.get("citations", []))
            if profile == "fixture":
                result["output"] = {k: output[k] for k in fields}
        report["cases"].append(row)
        Path(__file__).with_name("results").joinpath("claim-baseline.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
