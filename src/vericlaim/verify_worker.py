"""Verify one evidence-only request read from stdin and return a receipt."""

import json
import sys

from .verifier import VerificationError, verify_request


MAX_REQUEST_BYTES = 128 * 1024


def main() -> int:
    try:
        payload = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        if len(payload) > MAX_REQUEST_BYTES:
            raise ValueError("verification request is too large")
        receipt = verify_request(json.loads(payload))
    except VerificationError as exc:
        print(json.dumps({"status": "rejected", "code": exc.code}))
        return 2
    except (ValueError, TypeError, RecursionError):
        print(json.dumps({"status": "rejected", "code": "invalid_verifier_request"}))
        return 2
    print(json.dumps(receipt))
    return 0


if __name__ == "__main__":
    sys.exit(main())
