"""Run a synthetic organizer claim without external dependencies."""

import argparse
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

from .pipeline import prepare_claim
from .verification_runner import VerifierUnavailable, verify_decision
from .verifier import VerificationError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("claim_id", help="Bundled claim ID, such as CLM-SYN-001 or CLM-DEMO-001")
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    args = parser.parse_args()
    try:
        evaluation = prepare_claim(args.data_root, args.claim_id)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "invalid_input", "error": str(exc)}), file=sys.stderr)
        return 2
    try:
        verify_decision(
            uuid4().hex, evaluation.snapshot, evaluation.contract_sha256, evaluation.result["decision"],
            mode=os.environ.get("VERICLAIM_VERIFIER_MODE", "process"),
        )
    except VerificationError:
        print(json.dumps({"status": "verification_rejected"}), file=sys.stderr)
        return 1
    except VerifierUnavailable:
        print(json.dumps({"status": "verifier_unavailable"}), file=sys.stderr)
        return 1
    print(json.dumps(evaluation.result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
