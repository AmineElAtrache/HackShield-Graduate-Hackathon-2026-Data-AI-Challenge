# Independent review of claim and retrieval labels

Use the files in the reviewer packet before opening the benchmark results or the author's reference labels. The cases and queries are shuffled and renamed. Complete the review from the evidence and policy supplied in this packet.

1. Read `claims.json` with `starter-policy.md`. Record the coverage decision (`covered`, `not_covered`, `undetermined`), route (`automatic`, `human_review`, `fraud_review`), risk (`low`, `unknown`, `high`), approved amount in euro cents and required clause IDs. Enter `null` if payment is withheld or inapplicable. Enter `0` for a verified covered amount of zero. Each packet includes the text estimate and synthetic SVG observation supplied to the evaluator.
2. Read `queries.json` with `extended-policy.md`. For each query, list the IDs of all clauses needed to answer it. Include a relevant exclusion or exception even if a general coverage clause already applies.
3. Enter your name and answers in `answers.json`. Set each row's status to `reviewed`, or set it to `unclear` and explain the missing or ambiguous evidence in `notes`. Return the completed answers before opening any reference labels.

## Team preparation

From the project root, generate the frozen synthetic inputs and the two separate packet folders.

```powershell
uv run --locked python eval/claims/scenario_matrix.py data/raw/review-matrix
uv run --locked python -m eval.claims.blind_review prepare --matrix data/raw/review-matrix --output data/raw/blind-review
```

Provide only the contents of `reviewer/` to the independent reviewer. Keep `owner-reference.json` with the evaluation owner. After you receive the completed answers, run the comparison.

```powershell
uv run --locked python -m eval.claims.blind_review compare --reference data/raw/blind-review/owner-reference.json --answers data/raw/blind-review/reviewer/answers.json --output data/raw/blind-review/comparison.json
```

The comparison reports agreement, disagreements and unresolved rows by dataset. Preserve the frozen labels and record agreed corrections in a new revision. This reviews the existing labels. A separate set of cases is still needed to measure independent generalization.
