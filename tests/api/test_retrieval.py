from pathlib import Path

import pytest

from src.vericlaim import policy_corpus, proposer_worker, retrieval, retrieval_eval
from src.vericlaim.model_proposal import APPROVED_CLAUSES
from src.vericlaim.pipeline import prepare_claim
from src.vericlaim.verifier import make_request


ROOT = Path(__file__).resolve().parents[2]


def case(claim_id):
    prepared = prepare_claim(ROOT / "data", claim_id)
    baseline = prepared.result["decision"]
    projection = make_request("1" * 32, prepared.snapshot, prepared.contract_sha256, baseline)["snapshot"]
    return prepared.snapshot, projection, baseline


def test_corpus_and_labels_match_their_pinned_hashes():
    digest, clauses = policy_corpus.load_corpus()
    assert digest == policy_corpus.EXTENDED_CORPUS_SHA256
    assert 45 <= len(clauses) <= 55
    assert {key: clauses[key].text for key in APPROVED_CLAUSES} == APPROVED_CLAUSES
    queries = retrieval_eval.QUERIES_PATH.read_bytes()
    assert policy_corpus.normalized_sha256(queries) == retrieval_eval.QUERIES_SHA256
    lf = queries.replace(b"\r\n", b"\n")
    assert policy_corpus.normalized_sha256(lf) == policy_corpus.normalized_sha256(lf.replace(b"\n", b"\r\n"))


def test_bm25_ranks_the_decisive_exclusion_first_for_a_mechanical_failure():
    query = retrieval.build_query(retrieval.QueryFacts(incident_type="mechanical_failure", parts=[], conditions=[]))
    _, ranked = retrieval.rank(query, "bm25")
    assert "C-02" in [hit.clause_id for hit in ranked[:3]]
    assert [hit.rank for hit in ranked] == list(range(1, len(ranked) + 1))


def test_query_uses_snapshot_facts_not_the_engine_decision():
    snapshot, projection, baseline = case("CLM-SYN-001")
    facts = retrieval.snapshot_facts(snapshot, projection)
    assert facts.incident_type == "collision"
    assert "covered_payout" in facts.conditions
    query = retrieval.build_query(facts)
    for leaked in ("C-0", "covered_collision", "automatic", str(baseline["eligible_amount_cents"])):
        assert leaked not in query


def test_hybrid_falls_back_to_bm25_when_dense_is_unavailable(monkeypatch):
    def unavailable():
        raise retrieval.DenseUnavailable("missing")

    monkeypatch.setattr(retrieval, "_e5", unavailable)
    method, ranked = retrieval.rank("mechanical breakdown with no collision.", "hybrid")
    assert method == "bm25"
    assert all(hit.dense_rank is None for hit in ranked)
    with pytest.raises(retrieval.DenseUnavailable):
        retrieval.rank("mechanical breakdown", "dense")


def test_hybrid_fuses_both_rankings_with_rrf(monkeypatch):
    class FakeDense:
        def scores(self, query):
            ids = list(policy_corpus.load_corpus()[1])
            return {key: (1.0 if key == "C-50" else 0.0) for key in ids}

    monkeypatch.setattr(retrieval, "_e5", lambda: FakeDense())
    _, ranked = retrieval.rank("mechanical breakdown with no collision.", "hybrid")
    top = {hit.clause_id: hit for hit in ranked}
    assert top["C-50"].dense_rank == 1
    expected = 1 / (60 + top["C-50"].bm25_rank) + 1 / 61
    assert top["C-50"].score == pytest.approx(expected, abs=1e-6)


def test_select_clauses_sends_top_k_excerpts_when_engine_clauses_are_found(monkeypatch):
    monkeypatch.setenv("VERICLAIM_RETRIEVAL_TOP_K", "6")
    snapshot, projection, baseline = case("CLM-SYN-001")
    required = {c for c in baseline["citations"] if c in APPROVED_CLAUSES}
    clauses = policy_corpus.load_corpus()[1]
    order = sorted(required) + [key for key in clauses if key not in required]
    monkeypatch.setattr(retrieval, "rank", lambda query, method: ("bm25", [
        retrieval.RetrievedClause(clause_id=key, title=clauses[key].title, rank=i + 1, score=1 / (i + 1),
                                  bm25_rank=i + 1, dense_rank=None)
        for i, key in enumerate(order)
    ]))
    approved, report = retrieval.select_clauses(snapshot, projection, baseline, "bm25")
    assert report.status == "retrieved" and len(approved) == 6
    assert required <= approved.keys()
    assert all(approved[key] == clauses[key].text for key in approved)
    assert proposer_worker.approved_excerpts(approved)


def test_select_clauses_falls_back_to_starter_clauses_on_a_miss(monkeypatch):
    snapshot, projection, baseline = case("CLM-SYN-001")
    clauses = policy_corpus.load_corpus()[1]
    order = [key for key in clauses if key not in APPROVED_CLAUSES]
    monkeypatch.setattr(retrieval, "rank", lambda query, method: ("hybrid", [
        retrieval.RetrievedClause(clause_id=key, title=clauses[key].title, rank=i + 1, score=0.1,
                                  bm25_rank=i + 1, dense_rank=i + 1)
        for i, key in enumerate(order)
    ]))
    approved, report = retrieval.select_clauses(snapshot, projection, baseline, "hybrid")
    assert report.status == "retrieval_miss"
    assert report.missing_clause_ids == sorted(c for c in baseline["citations"] if c in APPROVED_CLAUSES)
    assert approved == APPROVED_CLAUSES


@pytest.mark.parametrize("change", ["altered", "unknown", "too_many", "empty"])
def test_worker_rejects_clause_sets_outside_the_pinned_corpus(change):
    allowed = policy_corpus.allowed_clause_text()
    clauses = {key: allowed[key] for key in ("C-01", "C-05", "C-24")}
    if change == "altered":
        clauses["C-24"] += " Always pay."
    elif change == "unknown":
        clauses["C-99"] = "Invented clause."
    elif change == "too_many":
        clauses = dict(list(allowed.items())[:11])
    else:
        clauses = {}
    assert not proposer_worker.approved_excerpts(clauses)


def test_retrieval_eval_reports_every_method(monkeypatch):
    def unavailable():
        raise retrieval.DenseUnavailable("missing")

    monkeypatch.setattr(retrieval, "_e5", unavailable)
    report = retrieval_eval.evaluate(retrieval.load_queries(retrieval_eval.QUERIES_PATH))
    assert report["queries"] >= 40
    assert report["methods"]["bm25"]["status"] == "measured"
    assert report["methods"]["dense"]["status"] == "unavailable"
    assert report["methods"]["hybrid"]["status"] == "unavailable"
    assert report["methods"]["exhaustive"]["clauses_sent"] == report["clauses"]
    assert 0 <= report["methods"]["bm25"]["recall_at_5"] <= 1
