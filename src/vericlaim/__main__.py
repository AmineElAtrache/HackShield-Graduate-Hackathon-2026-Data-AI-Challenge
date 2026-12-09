"""Run a synthetic organizer claim without external dependencies."""

import argparse
import json
import sys
from pathlib import Path

from .pipeline import evaluate_claim


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("claim_id", help="Organizer fixture ID, such as CLM-SYN-001")
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    args = parser.parse_args()
    try:
        result = evaluate_claim(args.data_root, args.claim_id)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "invalid_input", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
