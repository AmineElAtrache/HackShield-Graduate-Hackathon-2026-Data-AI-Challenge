import json

import pytest

from eval.claims import blind_review, scenario_matrix


@pytest.fixture(scope="module")
def packets(tmp_path_factory):
    root = tmp_path_factory.mktemp("blind-review")
    matrix = root / "matrix"
    scenario_matrix.build(matrix)
    output = root / "review"
    blind_review.prepare(matrix, output)
    return output


def test_prepared_reviewer_packet_excludes_reference_labels(packets):
    reviewer = packets / "reviewer"
    assert {path.name for path in reviewer.iterdir()} == {
        "claims.json", "queries.json", "answers.json", "starter-policy.md", "extended-policy.md", "README.md",
    }
    claims = blind_review.read(reviewer / "claims.json")
    queries = blind_review.read(reviewer / "queries.json")
    answers = blind_review.read(reviewer / "answers.json")
    assert len(claims) == 40 and len(queries) == 42
    for row in claims:
        assert set(row) == {"review_id", "incident", "policy", "estimated_amount_eur", "attachments"}
        assert "policy_id" not in row["policy"]
        assert set(row["attachments"]) <= {"observation.svg", "estimate.txt"}
    for row in queries:
        assert set(row) == {"review_id", "query"}
    for group in ("claims", "queries"):
        assert all(row["status"] is None for row in answers[group])
    assert "SYN-R-" not in (reviewer / "claims.json").read_text(encoding="utf-8")


def test_comparison_counts_disagreement_and_unresolved_rows(packets, tmp_path):
    reference = blind_review.read(packets / "owner-reference.json")
    answers = {"reviewer": "QA fixture"}
    for group, fields in (("claims", blind_review.CLAIM_FIELDS), ("queries", blind_review.QUERY_FIELDS)):
        answers[group] = [{"review_id": row["review_id"], "status": "reviewed",
                           **{field: row[field] for field in fields}} for row in reference[group]]
    answers["claims"][0].update(status="unclear", notes="The synthetic note is unclear.")
    answers["queries"][0].update(relevant=[])
    result_path = tmp_path / "comparison.json"
    answers_path = tmp_path / "answers.json"
    answers_path.write_text(json.dumps(answers), encoding="utf-8")
    blind_review.compare(packets / "owner-reference.json", answers_path, result_path)
    result = blind_review.read(result_path)
    assert result["claims"]["agreements"] == 39
    assert len(result["claims"]["unresolved"]) == 1
    assert result["queries"]["agreements"] == 41
    assert len(result["queries"]["disagreements"]) == 1
    answers["queries"][1].update(relevant=["C-99"])
    answers_path.write_text(json.dumps(answers), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid or duplicate clause IDs"):
        blind_review.compare(packets / "owner-reference.json", answers_path, result_path)
