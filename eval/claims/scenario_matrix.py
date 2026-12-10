"""Rebuild the frozen, single-author claim diagnostic in a new local directory."""

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import random
import shutil


ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = [
    ("accepted", "covered", "automatic", "low", ["C-01", "C-05"]),
    ("below_deductible", "covered", "automatic", "low", ["C-01", "C-05"]),
    ("mechanical", "not_covered", "automatic", "low", ["C-02"]),
    ("missing", "undetermined", "human_review", "unknown", ["C-03"]),
    ("partial", "undetermined", "human_review", "unknown", ["C-03"]),
    ("wrong_side", "undetermined", "human_review", "unknown", ["C-03"]),
    ("expired", "undetermined", "human_review", "unknown", ["C-01"]),
    ("early_only", "undetermined", "human_review", "unknown", ["C-03"]),
    ("gap_only", "undetermined", "human_review", "unknown", ["C-03"]),
    ("both", "undetermined", "fraud_review", "high", ["C-01", "C-04"]),
]


def build(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=False)
    pack = output / "challenge-data/synthetic-dataset"
    shutil.copytree(ROOT / "data/synthetic-dataset/contracts", pack / "contracts")
    rng = random.Random(4060)
    rows = SCENARIOS * 4
    rng.shuffle(rows)
    claims, policies, labels = [], [], []
    for i, (kind, decision, route, risk, clauses) in enumerate(rows, 1):
        claim_id, policy_id = f"SYN-R-{i:03d}", f"POL-R-{i:03d}"
        day = date(2026, 2, 1) + timedelta(days=rng.randrange(240))
        quote_day = day + timedelta(days=-2 if kind in {"early_only", "both"} else 2)
        deductible = rng.randrange(200, 400)
        amount = deductible - 37 if kind == "below_deductible" else rng.randrange(1200, 3400)
        declared = 2 * amount if kind in {"gap_only", "both"} else amount
        part = rng.choice(["portiere", "aile", "pare-chocs"])
        side = rng.choice(["gauche", "droite"])
        photo_side = {"gauche": "droite", "droite": "gauche"}[side] if kind == "wrong_side" else side
        folder = pack / claim_id
        folder.mkdir()
        (folder / "observation.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg"><title>Vue synthetique</title>'
            f'<desc>Zone rouge: {part} {photo_side}.</desc></svg>', encoding="utf-8",
        )
        attachments = [f"{claim_id}/observation.svg"]
        if kind != "missing":
            scope = f"{part} {side}" + (" partiel" if kind == "partial" else "")
            (folder / "estimate.txt").write_text(
                f"Zone: {scope}\nDate du devis: {quote_day}\nMontant total TTC: {amount} EUR\n",
                encoding="utf-8", newline="\r\n",
            )
            attachments.append(f"{claim_id}/estimate.txt")
        event = "mechanical_failure" if kind == "mechanical" else "collision"
        claims.append({
            "claim_id": claim_id, "policy_id": policy_id,
            "incident": {"date": str(day), "type": event, "description": f"Synthetic {event} report {i}"},
            "estimated_amount_eur": declared, "attachments": attachments,
        })
        policies.append({
            "policy_id": policy_id, "effective_from": "2025-01-01",
            "effective_to": "2025-12-31" if kind == "expired" else "2026-12-31",
            "coverage": ["collision_damage"], "deductible_eur": deductible,
        })
        labels.append({
            "claim_id": claim_id, "decision": decision, "route": route, "fraud_risk": risk,
            "eligible_amount_cents": max(0, amount - deductible) * 100 if decision == "covered" else None,
            "required_citations": clauses,
        })
    for path, records in [(pack / "claims.json", claims), (pack / "policies.json", policies),
                          (output / "challenge-labels.json", labels)]:
        path.write_text(json.dumps(records, indent=2), encoding="utf-8", newline="\r\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the data root and separate labels")
    build(parser.parse_args().output)
