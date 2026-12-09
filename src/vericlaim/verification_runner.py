"""Send a bounded evidence projection to a separate verification worker."""

import json
import re
import subprocess
import sys
from pathlib import Path

from .arbiter import Snapshot
from .verifier import VerificationError, canonical_digest, make_request


ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ["docker", "compose", "--file", str(ROOT / "compose.verifier.yaml")]
WORKER_TIMEOUT_SECONDS = 20


class VerifierUnavailable(RuntimeError):
    """The worker could not return a trustworthy verification receipt."""


def verify_decision(
    run_id: str, snapshot: Snapshot, contract_sha256: str, decision: dict, *, mode: str,
) -> dict:
    request = make_request(run_id, snapshot, contract_sha256, decision)
    container_name = f"vericlaim-verify-{run_id}"
    if mode == "container":
        command = [
            *COMPOSE, "run", "--pull", "never", "--rm", "-T", "--no-deps", "--name", container_name, "verifier",
        ]
    elif mode == "process":
        command = [sys.executable, "-B", "-m", "src.vericlaim.verify_worker"]
    else:
        raise VerifierUnavailable("Unsupported verifier mode.")

    try:
        completed = subprocess.run(
            command, input=json.dumps(request, allow_nan=False).encode(), capture_output=True,
            cwd=ROOT, timeout=WORKER_TIMEOUT_SECONDS, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        if mode == "container":
            try:
                subprocess.run(
                    ["docker", "rm", "-f", container_name], cwd=ROOT,
                    capture_output=True, check=False, timeout=5,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
        raise VerifierUnavailable("Verifier timed out.") from exc
    except OSError as exc:
        raise VerifierUnavailable("Verifier could not start.") from exc

    try:
        receipt = json.loads(completed.stdout)
    except (ValueError, UnicodeError) as exc:
        raise VerifierUnavailable("Verifier returned invalid output.") from exc
    if not isinstance(receipt, dict):
        raise VerifierUnavailable("Verifier returned an invalid receipt.")
    if completed.returncode == 2 and receipt.get("status") == "rejected":
        code = receipt.get("code")
        if isinstance(code, str) and re.fullmatch(r"[a-z0-9_]{1,64}", code):
            raise VerificationError(code)
    expected = {
        "status": "verified",
        "run_id": run_id,
        "snapshot_sha256": request["snapshot_sha256"],
        "decision_sha256": canonical_digest(decision),
    }
    if completed.returncode != 0 or receipt != expected:
        raise VerifierUnavailable("Verifier receipt did not match the submitted run.")
    return {**receipt, "isolation": mode}
