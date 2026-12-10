"""Compare two localhost claim APIs against the same claim IDs and offline labels."""

import argparse
import re
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter

from .contracts import CoverageOutcome, FixtureClaimRequest, SavedClaimResponse
from .evaluate import _expected_cases, _write_json
from .evaluation_metrics import summarize
from .verifier import canonical_digest


ROOT = Path(__file__).resolve().parents[2]
ClauseId = Annotated[str, StringConstraints(pattern=r"^C-[0-9]{2}$")]


class ExpectedCase(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    claim_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    decision: CoverageOutcome = Field(validation_alias=AliasChoices("decision", "coverage_decision"))
    route: Literal["automatic", "human_review", "fraud_review"]
    fraud_risk: Literal["low", "unknown", "high"]
    eligible_amount_cents: Annotated[int, Field(ge=0)] | None
    required_citations: list[ClauseId]


def _local_origin(value: str) -> str:
    url = urlsplit(value)
    try:
        port = url.port
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Supply a valid localhost port.") from exc
    if (
        url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}
        or port is None or port == 0
        or url.username is not None or url.password is not None
        or url.path not in {"", "/"} or url.query or url.fragment
    ):
        raise argparse.ArgumentTypeError("Supply a localhost HTTP origin with its port.")
    host = "[::1]" if url.hostname == "::1" else "127.0.0.1"
    return f"http://{host}:{port}"


def _measure(client: httpx.Client, label: ExpectedCase) -> dict:
    started = perf_counter()
    row = {"expected": label.model_dump(), "decision": None, "evidence_store": None, "error": None}
    try:
        payload = FixtureClaimRequest(fixture_id=label.claim_id).model_dump()
        response = client.post("/api/claims", json=payload).raise_for_status()
        run_id = response.headers["X-Run-Id"]
        if not re.fullmatch(r"[0-9a-f]{32}", run_id):
            raise ValueError("Invalid saved run ID.")
        saved_response = client.get(f"/api/claims/{run_id}").raise_for_status()
        saved = SavedClaimResponse.model_validate_json(saved_response.content)
        decision = saved.decision.model_dump(mode="json")
        receipt = saved.verification
        if (
            saved.run_id != run_id or saved.decision.claim_id != label.claim_id
            or saved.evidence_store.claim_id != label.claim_id
            or receipt is None or receipt.run_id != run_id
            or receipt.decision_sha256 != canonical_digest(decision)
        ):
            raise ValueError("Saved run and receipt did not match.")
        row.update(
            run_id=run_id,
            decision=decision,
            evidence_store=saved.evidence_store.model_dump(mode="json"),
            verification=receipt.model_dump(mode="json"),
            model_stages=saved.model_stages or {},
            model_calls=[call.model_dump(mode="json") for call in saved.model_calls],
            proposal_rejection_reason=saved.proposal_rejection_reason,
        )
    except httpx.HTTPStatusError as exc:
        row["error"] = f"http_{exc.response.status_code}"
    except httpx.RequestError:
        row["error"] = "api_unavailable"
    except (ValueError, KeyError):
        row["error"] = "invalid_saved_run"
    row["duration_ms"] = round((perf_counter() - started) * 1000, 3)
    return row


def compare(
    baseline: httpx.Client, assisted: httpx.Client, labels: list[ExpectedCase],
    hosted: httpx.Client | None = None,
) -> dict:
    arms = {"baseline": baseline, "assisted": assisted}
    if hosted is not None:
        arms["hosted"] = hosted
    records = {name: [] for name in arms}
    for index, label in enumerate(labels):
        names = tuple(arms)
        shift = index % len(names)
        for name in names[shift:] + names[:shift]:
            records[name].append(_measure(arms[name], label))
    profiles = {}
    for name, rows in records.items():
        stages = Counter(
            f"{stage}:{outcome}" for row in rows for stage, outcome in row.get("model_stages", {}).items()
        )
        providers = Counter(
            f"{call['provider']}:{call['status']}" for row in rows for call in row.get("model_calls", [])
        )
        profiles[name] = {
            "metrics": summarize(rows), "model_stage_counts": dict(stages),
            "provider_call_counts": dict(providers), "cases": rows,
        }
    check = {
        "baseline_model_stages_absent": not profiles["baseline"]["model_stage_counts"],
        "assisted_model_stages_observed": bool(profiles["assisted"]["model_stage_counts"]),
    }
    if hosted is not None:
        check["hosted_provider_calls_observed"] = any(
            key.split(":")[0] in {"meta", "openai"} for key in profiles["hosted"]["provider_call_counts"]
        )
    return {
        "profile": "matched_claim_api",
        "labels_sha256": canonical_digest([label.model_dump() for label in labels]),
        "profile_check": check,
        "arms": profiles,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=_local_origin, default="http://127.0.0.1:8000")
    parser.add_argument("--assisted", type=_local_origin, required=True)
    parser.add_argument("--hosted", type=_local_origin, help="An API started with VERICLAIM_MODEL_MODE=hosted")
    parser.add_argument("--labels", type=Path, help="A local JSON array of expected cases")
    parser.add_argument("--output", type=Path, default=Path("data/raw/profile-comparison.json"))
    args = parser.parse_args()
    origins = [args.baseline, args.assisted] + ([args.hosted] if args.hosted else [])
    if len(set(origins)) != len(origins):
        parser.error("Use a different origin for each API profile.")

    adapter = TypeAdapter(list[ExpectedCase])
    try:
        labels = (
            adapter.validate_json(args.labels.read_bytes())
            if args.labels else adapter.validate_python(_expected_cases(ROOT / "data"))
        )
    except (OSError, ValueError, KeyError) as exc:
        parser.error(f"Could not read the evaluation labels: {exc}")
    if not labels or len({item.claim_id for item in labels}) != len(labels):
        parser.error("Supply at least one expected case and use each claim ID once.")

    options = {"timeout": 240, "trust_env": False}
    with (
        httpx.Client(base_url=args.baseline, **options) as baseline,
        httpx.Client(base_url=args.assisted, **options) as assisted,
        httpx.Client(base_url=args.hosted or args.assisted, **options) as hosted,
    ):
        report = compare(baseline, assisted, labels, hosted if args.hosted else None)
    report["label_source"] = "supplied_manifest" if args.labels else "public_organizer"
    _write_json(args.output, report)
    for name, result in report["arms"].items():
        metrics = result["metrics"]
        print(f"{name}: {metrics['completed']}/{metrics['attempted']} verified, {metrics['failures']} failed")
    if not all(report["profile_check"].values()):
        print("Profile check failed. Ensure one API runs with models off and the other attempts a model.", file=sys.stderr)
    print(f"Comparison written to {args.output}")
    ready = all(report["profile_check"].values()) and all(
        result["metrics"]["failures"] == 0 for result in report["arms"].values()
    )
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())
