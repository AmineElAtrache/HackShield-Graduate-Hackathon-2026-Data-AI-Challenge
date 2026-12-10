"""Score BM25, E5 and hybrid clause retrieval against the pinned labeled queries."""

import argparse
import json
import sys
from pathlib import Path
from statistics import median
from time import perf_counter

from .policy_corpus import EXCLUSION_CLAUSES, ROOT, load_corpus, normalized_sha256
from .retrieval import QUERY_BUILDER_VERSION, DenseUnavailable, build_query, load_queries, rank


QUERIES_PATH = ROOT / "data" / "policy-corpus" / "queries.json"
QUERIES_SHA256 = "b379b265d452bf6bae2d3f32d83b3c1c33fc3a3e2a5c233b7cdfda7558f32eb5"
MISSED_EXCLUSION_K = 5


def _metrics(rankings: list[list[str]], labels: list[set[str]], latencies: list[float]) -> dict:
    def recall(k: int) -> float:
        return round(sum(len(set(ranked[:k]) & relevant) / len(relevant)
                         for ranked, relevant in zip(rankings, labels)) / len(labels), 4)

    reciprocal = []
    missed = []
    for ranked, relevant in zip(rankings, labels):
        first = next((index + 1 for index, key in enumerate(ranked[:10]) if key in relevant), None)
        reciprocal.append(1 / first if first else 0.0)
        exclusions = relevant & EXCLUSION_CLAUSES
        missed.append(bool(exclusions - set(ranked[:MISSED_EXCLUSION_K])))
    return {
        "recall_at_1": recall(1), "recall_at_3": recall(3), "recall_at_5": recall(5),
        "mrr_at_10": round(sum(reciprocal) / len(reciprocal), 4),
        "missed_exclusions_at_5": sum(missed),
        "queries_with_exclusions": sum(bool(relevant & EXCLUSION_CLAUSES) for relevant in labels),
        "latency_ms_p50": round(median(latencies), 3), "latency_ms_max": round(max(latencies), 3),
    }


def evaluate(queries: list[dict]) -> dict:
    corpus_sha256, clauses = load_corpus()
    labels = [set(item["relevant"]) for item in queries]
    unknown = set().union(*labels) - clauses.keys()
    if unknown:
        raise ValueError(f"labels cite unknown clauses: {sorted(unknown)}")
    methods = {}
    per_query: dict[str, dict] = {item["query_id"]: {"relevant": item["relevant"]} for item in queries}
    for method in ("bm25", "dense", "hybrid"):
        rankings, latencies = [], []
        try:
            for item in queries:
                started = perf_counter()
                used, ranked = rank(build_query(item["facts"]), method)
                latencies.append((perf_counter() - started) * 1000)
                if used != method:
                    raise DenseUnavailable("dense retrieval unavailable")
                ids = [hit.clause_id for hit in ranked]
                rankings.append(ids)
                per_query[item["query_id"]][method] = ids[:5]
        except DenseUnavailable:
            methods[method] = {"status": "unavailable", "reason": "install the retrieval dependency group"}
            continue
        # Exclude the first call, which loads the model and cached index.
        methods[method] = {"status": "measured", **_metrics(rankings, labels, latencies[1:] or latencies)}
    passages = [clause.text for clause in clauses.values()]
    methods["exhaustive"] = {
        "status": "reference",
        "clauses_sent": len(passages),
        "context_chars": sum(map(len, passages)),
        "note": "Every clause is sent, so recall is 1.0 by construction; compare its context size.",
    }
    return {
        "corpus_sha256": corpus_sha256,
        "clauses": len(clauses),
        "queries": len(queries),
        "query_builder_version": QUERY_BUILDER_VERSION,
        "fusion": "reciprocal rank fusion, k=60",
        "dense_model": "intfloat/multilingual-e5-small",
        "methods": methods,
        "per_query_top5": per_query,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", type=Path, default=QUERIES_PATH)
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "retrieval.json")
    args = parser.parse_args()
    data = args.queries.read_bytes()
    queries_sha256 = normalized_sha256(data)
    if args.queries == QUERIES_PATH and queries_sha256 != QUERIES_SHA256:
        parser.error("queries.json changed after its hash was pinned; re-pin QUERIES_SHA256 deliberately")
    report = evaluate(load_queries(args.queries))
    report["queries_sha256"] = queries_sha256
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for method, result in report["methods"].items():
        if result["status"] == "measured":
            print(f"{method:>10}: R@1 {result['recall_at_1']:.3f}  R@3 {result['recall_at_3']:.3f}  "
                  f"R@5 {result['recall_at_5']:.3f}  MRR@10 {result['mrr_at_10']:.3f}  "
                  f"missed exclusions {result['missed_exclusions_at_5']}/{result['queries_with_exclusions']}")
        else:
            print(f"{method:>10}: {result['status']}")
    print(f"Retrieval report written to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
