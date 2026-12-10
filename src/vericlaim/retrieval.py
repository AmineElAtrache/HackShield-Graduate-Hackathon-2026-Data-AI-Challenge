"""Rank extended-policy clauses for a claim with BM25, multilingual E5 and reciprocal rank fusion."""

from __future__ import annotations

import math
import os
import re
from collections import Counter
from functools import cache
from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .arbiter import Snapshot
from .model_proposal import APPROVED_CLAUSES
from .policy_corpus import ROOT, Clause, load_corpus


Method = Literal["bm25", "dense", "hybrid"]
RRF_K = 60
DEFAULT_TOP_K = 6
E5_MODEL = "intfloat/multilingual-e5-small"
CACHE_DIR = ROOT / "data" / "raw" / "retrieval-cache"
STOPWORDS = frozenset(
    "a an and are as at be by for from has have in is it its of on or that the this to was were "
    "with without when which who not no any under after before during per than".split()
)

INCIDENT_PHRASES = {
    "collision": "collision damage to the insured vehicle",
    "mechanical_failure": "mechanical breakdown with no collision",
    "unsupported": "incident type outside the automatic rules",
    "glass": "broken windscreen glass",
    "theft": "the whole car was stolen",
    "attempted_theft": "someone tried to steal the car and forced the lock",
    "vandalism": "car deliberately damaged by strangers",
    "contents_theft": "personal belongings stolen from inside the car",
    "fire": "the car caught fire",
    "natural_event": "hailstorm damage to the bodywork",
    "animal": "hit a deer on the road",
    "hit_and_run": "the other driver drove away after the crash",
    "parked": "damage found on the car while it was parked",
    "single_vehicle": "the car hit a pole with no other vehicle involved",
    "electrical_failure": "battery and sensors stopped working",
    "engine_failure": "engine overheated and seized",
}
CONDITION_PHRASES = {
    "covered_payout": "compute the payout after the deductible",
    "coverage_inactive": "incident date outside the policy period or collision cover not active",
    "missing_policy": "policy terms missing",
    "missing_repair_estimate": "no repair estimate or damage evidence supplied",
    "uncertain_repair_scope": "repair estimate parts do not match the photographs",
    "partial_estimate": "the estimate is partial or provisional",
    "unrelated_bodywork": "bodywork repair quote unrelated to the declared breakdown",
    "pre_incident_estimate": "repair estimate dated before the incident",
    "material_amount_gap": "declared amount far from the estimate total",
    "claimant_statement_conflict": "claimant voice statement contradicts the claim form",
    "small_chip": "small chip outside the driver's view",
    "police_report": "police report filed",
    "towing": "vehicle towed to a garage",
    "rental": "needs a hire car while repairs are done",
    "racing": "damage happened during a track day",
    "unlicensed": "driver had no valid licence",
    "alcohol": "driver was drunk",
    "commercial_use": "car used for paid deliveries",
    "wear_and_tear": "rust and worn parts from age",
    "tyre_only": "only a tyre and wheel rim damaged",
    "total_loss": "repair cost higher than the car's value",
    "prior_damage": "same parts were damaged before the incident",
    "duplicate_claim": "damage already paid under another claim",
    "intentional": "owner may have damaged the car on purpose",
    "civil_unrest": "car damaged during riots",
    "high_estimate": "estimate above EUR 5000",
    "premium_unpaid": "premium unpaid at the time of the incident",
}


class QueryFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    incident_type: Annotated[str, Field(pattern=r"^[a-z_]{1,40}$")]
    parts: Annotated[list[tuple[str, str]], Field(max_length=12)]
    conditions: Annotated[list[str], Field(max_length=12)]


class RetrievedClause(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause_id: str
    title: str
    rank: int = Field(ge=1)
    score: float
    bm25_rank: int | None
    dense_rank: int | None


class RetrievalReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["retrieved", "retrieval_miss"]
    method: Method
    requested_method: Method
    corpus_sha256: str
    top_k: int
    hits: list[RetrievedClause]
    approved_clause_ids: list[str]
    missing_clause_ids: list[str]
    duration_ms: float


QUERY_BUILDER_VERSION = 2


def build_query(facts: QueryFacts) -> str:
    # Damaged parts do not decide which clause applies, and in version 1 they pulled the
    # photograph and parked-car clauses to the top of nearly every ranking.
    incident = INCIDENT_PHRASES.get(facts.incident_type, facts.incident_type.replace("_", " "))
    conditions = [CONDITION_PHRASES[code] for code in facts.conditions if code in CONDITION_PHRASES]
    return ". ".join([incident, *conditions]) + "."


def snapshot_facts(snapshot: Snapshot, projection: dict) -> QueryFacts:
    """Describe the claim from normalized facts only, never from the engine's decision."""
    parts = {tuple(part) for part in (projection["repair"] or {}).get("parts", [])}
    for image in projection["images"]:
        parts.update(tuple(part) for part in image["parts"])
    conditions: list[str] = []
    policy = projection["policy"]
    if policy is None:
        conditions.append("missing_policy")
    elif not policy["collision_line"] or not (
        policy["effective_from"] <= projection["incident_date"] <= policy["effective_to"]
    ):
        conditions.append("coverage_inactive")
    repair = projection["repair"]
    if repair is None:
        conditions.append("missing_repair_estimate")
    elif repair["partial"]:
        conditions.append("partial_estimate")
    elif snapshot.repair_link == "unrelated":
        conditions.append("unrelated_bodywork")
    elif snapshot.repair_link == "unknown":
        conditions.append("uncertain_repair_scope")
    conditions.extend(signal.code for signal in snapshot.signals)
    if snapshot.statement_conflicts:
        conditions.append("claimant_statement_conflict")
    if (projection["incident_type"] == "collision" and snapshot.repair_link == "provisional"
            and not snapshot.signals and not snapshot.statement_conflicts
            and "coverage_inactive" not in conditions and policy is not None):
        conditions.append("covered_payout")
    return QueryFacts(
        incident_type=projection["incident_type"], parts=sorted(parts), conditions=conditions,
    )


def tokenize(text: str) -> list[str]:
    tokens = []
    for token in re.findall(r"[a-z0-9]+", text.casefold().replace("`", " ").replace("_", " ")):
        if token in STOPWORDS:
            continue
        for suffix, replacement in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
            if len(token) - len(suffix) >= 3 and token.endswith(suffix):
                token = token[: -len(suffix)] + replacement
                break
        tokens.append(token)
    return tokens


class BM25:
    def __init__(self, documents: dict[str, str], k1: float = 1.5, b: float = 0.75) -> None:
        self.ids = list(documents)
        self.terms = [Counter(tokenize(documents[key])) for key in self.ids]
        self.lengths = [sum(terms.values()) for terms in self.terms]
        self.average = sum(self.lengths) / len(self.lengths)
        frequency = Counter(term for terms in self.terms for term in terms)
        count = len(self.ids)
        self.idf = {term: math.log(1 + (count - df + 0.5) / (df + 0.5)) for term, df in frequency.items()}
        self.k1, self.b = k1, b

    def scores(self, query: str) -> dict[str, float]:
        query_terms = tokenize(query)
        result = {}
        for key, terms, length in zip(self.ids, self.terms, self.lengths):
            score = 0.0
            norm = self.k1 * (1 - self.b + self.b * length / self.average)
            for term in query_terms:
                tf = terms.get(term, 0)
                if tf:
                    score += self.idf[term] * tf * (self.k1 + 1) / (tf + norm)
            result[key] = score
        return result


class DenseUnavailable(RuntimeError):
    pass


class E5Index:
    def __init__(self, corpus_sha256: str, clauses: dict[str, Clause]) -> None:
        try:
            import numpy as np
            from sentence_transformers import SentenceTransformer
        except ImportError:
            raise DenseUnavailable("install the retrieval dependency group") from None
        self.np = np
        self.ids = list(clauses)
        self.model = SentenceTransformer(E5_MODEL, device="cpu")
        cache_path = CACHE_DIR / f"{corpus_sha256[:16]}-multilingual-e5-small.npy"
        if cache_path.exists():
            matrix = np.load(cache_path)
        else:
            passages = [f"passage: {clauses[key].passage}" for key in self.ids]
            matrix = self.model.encode(passages, normalize_embeddings=True, convert_to_numpy=True)
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            np.save(cache_path, matrix)
        if matrix.shape[0] != len(self.ids):
            raise DenseUnavailable("cached index does not match the corpus")
        self.matrix = matrix

    def scores(self, query: str) -> dict[str, float]:
        vector = self.model.encode([f"query: {query}"], normalize_embeddings=True, convert_to_numpy=True)[0]
        similarities = self.matrix @ vector
        return {key: float(value) for key, value in zip(self.ids, similarities)}


@cache
def _bm25() -> BM25:
    return BM25({key: clause.passage for key, clause in load_corpus()[1].items()})


@cache
def _e5() -> E5Index:
    digest, clauses = load_corpus()
    return E5Index(digest, clauses)


def _ranking(scores: dict[str, float]) -> list[str]:
    return sorted(scores, key=lambda key: (-scores[key], key))


def rank(query: str, method: Method) -> tuple[Method, list[RetrievedClause]]:
    """Return every clause ranked. Hybrid falls back to BM25 when E5 is unavailable."""
    clauses = load_corpus()[1]
    lexical = _ranking(_bm25().scores(query)) if method in {"bm25", "hybrid"} else []
    dense: list[str] = []
    if method in {"dense", "hybrid"}:
        try:
            dense = _ranking(_e5().scores(query))
        except DenseUnavailable:
            if method == "dense":
                raise
            method = "bm25"
    bm25_rank = {key: index + 1 for index, key in enumerate(lexical)}
    dense_rank = {key: index + 1 for index, key in enumerate(dense)}
    if method == "hybrid":
        fused = {key: 1 / (RRF_K + bm25_rank[key]) + 1 / (RRF_K + dense_rank[key]) for key in clauses}
    elif method == "dense":
        fused = {key: 1 / dense_rank[key] for key in clauses}
    else:
        fused = {key: 1 / bm25_rank[key] for key in clauses}
    order = _ranking(fused)
    return method, [
        RetrievedClause(
            clause_id=key, title=clauses[key].title, rank=index + 1, score=round(fused[key], 6),
            bm25_rank=bm25_rank.get(key), dense_rank=dense_rank.get(key),
        )
        for index, key in enumerate(order)
    ]


def retrieval_method() -> Method | None:
    value = os.environ.get("VERICLAIM_RETRIEVAL", "off")
    if value == "off":
        return None
    if value not in {"bm25", "dense", "hybrid"}:
        raise ValueError("VERICLAIM_RETRIEVAL must be off, bm25, dense or hybrid")
    return value


def top_k() -> int:
    value = os.environ.get("VERICLAIM_RETRIEVAL_TOP_K", str(DEFAULT_TOP_K))
    if not re.fullmatch(r"[1-9]|10", value):
        raise ValueError("VERICLAIM_RETRIEVAL_TOP_K must be between 1 and 10")
    return int(value)


def select_clauses(
    snapshot: Snapshot, projection: dict, baseline: dict, method: Method,
) -> tuple[dict[str, str], RetrievalReport]:
    """Return the excerpts a model may read and a content-free report of the ranking.

    When retrieval misses a starter clause the deterministic engine cites, the model reads
    the five starter clauses instead, so retrieval can never hide the decisive clause."""
    started = perf_counter()
    digest, clauses = load_corpus()
    k = top_k()
    query = build_query(snapshot_facts(snapshot, projection))
    used, ranked = rank(query, method)
    hits = ranked[:k]
    required = {citation for citation in baseline["citations"] if citation in APPROVED_CLAUSES}
    missing = sorted(required - {hit.clause_id for hit in hits})
    if missing:
        approved = {key: APPROVED_CLAUSES[key] for key in projection["clause_ids"]}
    else:
        approved = {hit.clause_id: clauses[hit.clause_id].text for hit in hits}
    report = RetrievalReport(
        status="retrieval_miss" if missing else "retrieved", method=used, requested_method=method,
        corpus_sha256=digest, top_k=k, hits=hits, approved_clause_ids=sorted(approved),
        missing_clause_ids=missing, duration_ms=round((perf_counter() - started) * 1000, 3),
    )
    return approved, report


def load_queries(path: Path) -> list[dict]:
    import json

    items = json.loads(path.read_text(encoding="utf-8"))
    for item in items:
        item["facts"] = QueryFacts.model_validate(
            {**item["facts"], "parts": [tuple(part) for part in item["facts"]["parts"]]}
        )
    return items
