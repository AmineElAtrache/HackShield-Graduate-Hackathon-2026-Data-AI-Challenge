"""Prepare and reconcile a blind review of the frozen claim and retrieval labels."""

import argparse
import json
from pathlib import Path
import random
import re
import shutil

from pydantic import TypeAdapter

from src.vericlaim.compare_profiles import ExpectedCase
from src.vericlaim.policy_corpus import load_corpus, normalized_sha256
from src.vericlaim.retrieval import build_query, load_queries
from src.vericlaim.retrieval_eval import QUERIES_PATH, QUERIES_SHA256
from src.vericlaim.verifier import canonical_digest


ROOT = Path(__file__).resolve().parents[2]
CLAIM_FIELDS = ("decision", "route", "fraud_risk", "eligible_amount_cents", "required_citations")
QUERY_FIELDS = ("relevant",)


def read(path: Path):
    return json.loads(path.read_bytes())


def write(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def claim_packets(folder: Path) -> tuple[list[dict], list[dict]]:
    data = folder / "challenge-data/synthetic-dataset"
    labels = TypeAdapter(list[ExpectedCase]).validate_json((folder / "challenge-labels.json").read_bytes())
    expected_hash = read(ROOT / "results/hybrid-profile-comparison.json")["cohorts"]["matrix"]["labels_sha256"]
    if canonical_digest([label.model_dump() for label in labels]) != expected_hash:
        raise ValueError("The claim labels do not match the frozen comparison.")
    claims = read(data / "claims.json")
    policies = {policy["policy_id"]: policy for policy in read(data / "policies.json")}
    answer_key = {label.claim_id: label.model_dump() for label in labels}
    if len(claims) != len(answer_key) or {claim["claim_id"] for claim in claims} != answer_key.keys():
        raise ValueError("Claims and reference labels must cover the same cases.")
    random.Random(4061).shuffle(claims)
    packets, references = [], []
    for index, claim in enumerate(claims, 1):
        review_id = f"Claim-{index:02d}"
        incident = dict(claim["incident"])
        incident["description"] = re.sub(r"\s+report \d+$", " report", incident["description"])
        policy = {key: value for key, value in policies[claim["policy_id"]].items() if key != "policy_id"}
        attachments = {}
        case_dir = (data / claim["claim_id"]).resolve()
        for name in claim["attachments"]:
            path = (data / name).resolve()
            if path.parent != case_dir or path.name not in {"estimate.txt", "observation.svg"}:
                raise ValueError(f"{review_id} has an unexpected synthetic attachment.")
            attachments[path.name] = path.read_text(encoding="utf-8")
        packets.append({"review_id": review_id, "incident": incident, "policy": policy,
                        "estimated_amount_eur": claim["estimated_amount_eur"], "attachments": attachments})
        references.append({"review_id": review_id, **answer_key[claim["claim_id"]]})
    return packets, references


def query_packets() -> tuple[list[dict], list[dict]]:
    if normalized_sha256(QUERIES_PATH.read_bytes()) != QUERIES_SHA256:
        raise ValueError("The retrieval queries do not match the frozen evaluation.")
    queries = load_queries(QUERIES_PATH)
    random.Random(4062).shuffle(queries)
    packets, references = [], []
    for index, query in enumerate(queries, 1):
        review_id = f"Query-{index:02d}"
        packets.append({"review_id": review_id, "query": build_query(query["facts"])})
        references.append({"review_id": review_id, "query_id": query["query_id"], "relevant": query["relevant"]})
    return packets, references


def prepare(matrix: Path, output: Path) -> None:
    claims, claim_reference = claim_packets(matrix)
    queries, query_reference = query_packets()
    _, clauses = load_corpus()
    reviewer = output / "reviewer"
    reviewer.mkdir(parents=True, exist_ok=False)
    write(reviewer / "claims.json", claims)
    write(reviewer / "queries.json", queries)
    answers = {
        group: [{"review_id": row["review_id"], "status": None,
                 **dict.fromkeys(fields), "notes": ""} for row in rows]
        for group, rows, fields in (("claims", claims, CLAIM_FIELDS), ("queries", queries, QUERY_FIELDS))
    }
    write(reviewer / "answers.json", {"reviewer": "", **answers})
    shutil.copyfile(ROOT / "data/synthetic-dataset/contracts/auto-policy-synthetic.md", reviewer / "starter-policy.md")
    shutil.copyfile(ROOT / "data/policy-corpus/auto-policy-extended.md", reviewer / "extended-policy.md")
    shutil.copyfile(Path(__file__).with_name("INDEPENDENT_REVIEW.md"), reviewer / "README.md")
    write(output / "owner-reference.json", {"claims": claim_reference, "queries": query_reference,
                                            "clause_ids": sorted(clauses)})
    print(f"Prepared {len(claims)} claim and {len(queries)} query packets. The reference stays outside reviewer/.")


def compare_group(rows: list[dict], reference: list[dict], fields: tuple[str, ...], clause_ids: set[str]) -> dict:
    by_id = {row["review_id"]: row for row in rows}
    if len(by_id) != len(rows) or by_id.keys() != {label["review_id"] for label in reference}:
        raise ValueError("Return exactly one answer for every review ID.")
    differences, unresolved = [], []
    for expected in reference:
        ident = expected["review_id"]
        row = by_id[ident]
        if row.get("status") == "unclear" and row.get("notes", "").strip():
            unresolved.append({"review_id": ident, "notes": row["notes"]})
            continue
        if row.get("status") != "reviewed":
            raise ValueError(f"{ident} needs status reviewed or unclear with a reason.")
        values = {field: row[field] for field in fields}
        if fields == CLAIM_FIELDS:
            ExpectedCase.model_validate({"claim_id": ident, **values})
        citation_field = fields[-1]
        citations = values[citation_field]
        if (not isinstance(citations, list) or not all(isinstance(item, str) for item in citations)
                or not set(citations) <= clause_ids or len(citations) != len(set(citations))):
            raise ValueError(f"{ident} has invalid or duplicate clause IDs.")
        changed = {
            field: {"reference": expected[field], "reviewer": values[field]}
            for field in fields
            if (set(values[field]) != set(expected[field]) if field == citation_field else values[field] != expected[field])
        }
        if changed:
            differences.append({"review_id": ident, "differences": changed, "notes": row.get("notes", "")})
    return {"total": len(reference), "agreements": len(reference) - len(differences) - len(unresolved),
            "disagreements": differences, "unresolved": unresolved}


def compare(reference_path: Path, answers_path: Path, output: Path) -> None:
    if output.resolve() in {reference_path.resolve(), answers_path.resolve()}:
        raise ValueError("Choose a separate output path for the comparison.")
    reference, answers = read(reference_path), read(answers_path)
    if not answers.get("reviewer", "").strip():
        raise ValueError("Record the independent reviewer's name before comparison.")
    result = {"reviewer": answers["reviewer"], "answers_sha256": canonical_digest(answers)}
    for group, fields in (("claims", CLAIM_FIELDS), ("queries", QUERY_FIELDS)):
        result[group] = compare_group(answers[group], reference[group], fields, set(reference["clause_ids"]))
    write(output, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("prepare")
    create.add_argument("--matrix", type=Path, required=True)
    create.add_argument("--output", type=Path, required=True)
    reconcile = commands.add_parser("compare")
    reconcile.add_argument("--reference", type=Path, required=True)
    reconcile.add_argument("--answers", type=Path, required=True)
    reconcile.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.matrix, args.output)
    else:
        compare(args.reference, args.answers, args.output)
