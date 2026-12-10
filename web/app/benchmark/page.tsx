import Link from "next/link";
import { benchmarkCases, benchmarkMetrics } from "../../lib/dashboard-data";
import comparison from "../../../results/claim-comparison.json";
import retrievalReport from "../../../results/retrieval.json";

export const metadata = { title: "Model benchmark" };

type RankedMetrics = {
  status: string;
  recall_at_1?: number;
  recall_at_3?: number;
  recall_at_5?: number;
  mrr_at_10?: number;
  missed_exclusions_at_5?: number;
  queries_with_exclusions?: number;
  latency_ms_p50?: number;
};

const retrievalRows: [string, RankedMetrics][] = [
  ["BM25", retrievalReport.methods.bm25],
  ["E5 dense", retrievalReport.methods.dense],
  ["BM25 + E5 (RRF)", retrievalReport.methods.hybrid],
];

function score(value: number | undefined): string {
  return value === undefined ? "—" : value.toFixed(3);
}

export default function BenchmarkPage() {
  const metrics = benchmarkMetrics;
  const cohorts = [
    ...comparison.cohorts.map(cohort => ({ ...cohort, isolation: "Process" })),
    ...comparison.isolated.cohorts.map(cohort => ({ ...cohort, isolation: "Docker" })),
  ];
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Model Benchmark</h1>
          <p>Verified claim decisions and model proposals on synthetic cases.</p>
        </div>
        <Link className="button secondary" href="/">Back to dashboard</Link>
      </div>
      <section className="panel" aria-labelledby="fixture-measurement">
        <h2 id="fixture-measurement">Fixture results</h2>
        <dl className="metrics">
          <div><dt>Matched decisions and routes</dt><dd>{Math.round(metrics.joint_decision_route_accuracy * metrics.attempted)} / {metrics.attempted}</dd></div>
          <div><dt>Citation references resolved</dt><dd>{metrics.citations.resolved} / {metrics.citations.cited}</dd></div>
          <div><dt>p95 latency</dt><dd>{(metrics.latency_ms.p95 / 1000).toFixed(2)}s</dd></div>
        </dl>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Claim</th><th>Decision</th><th>Route</th></tr></thead>
            <tbody>
            {benchmarkCases.map(({ decision }) => (
              <tr key={decision.claim_id}><td>{decision.claim_id}</td><td>{decision.decision.replaceAll("_", " ")}</td><td>{decision.route.replaceAll("_", " ")}</td></tr>
            ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="panel" aria-labelledby="matched-results">
        <h2 id="matched-results">Matched baseline and assisted runs</h2>
        <p>Both profiles used identical inputs within each comparison. In the Docker run the
          verifier and assisted proposal worker ran in separate containers. The scenario matrix
          has four variations of ten templates, labeled by one author.</p>
        <div className="table-wrap"><table>
          <thead><tr><th>Cases</th><th>Isolation</th><th>Profile</th><th>Decision and route correct</th>
            <th>Unsafe / automatic</th><th>Proposals accepted</th><th>p95</th></tr></thead>
          <tbody>{cohorts.flatMap(cohort => Object.entries(cohort.arms).map(([name, arm]) => {
            const m = arm.metrics;
            return <tr key={cohort.isolation + cohort.name + name}><td>{cohort.name}</td>
              <td>{cohort.isolation}</td><td>{name}</td>
              <td>{Math.round(m.joint_decision_route_accuracy * m.attempted)} / {m.attempted}</td>
              <td>{m.unsafe_automatic} / {m.automatic}</td>
              <td>{name === "assisted" ? cohort.arms.assisted.stage_counts["proposal:verified"] + " / " + m.attempted : "—"}</td>
              <td>{(m.latency_ms.p95 / 1000).toFixed(2)} s</td></tr>;
          }))}</tbody>
        </table></div>
      </section>
      <section className="panel" aria-labelledby="retrieval-results">
        <h2 id="retrieval-results">Clause retrieval</h2>
        <p>{retrievalReport.queries} labeled queries over a {retrievalReport.clauses}-clause synthetic policy. One
          author wrote the labels, and the query builder was revised once after the first measurement, so these
          figures are optimistic. Sending every clause ({retrievalReport.methods.exhaustive.clauses_sent} clauses,
          {" "}{retrievalReport.methods.exhaustive.context_chars.toLocaleString("en-GB")} characters) remains the fallback.</p>
        <div className="table-wrap"><table>
          <thead><tr><th>Method</th><th>Recall@1</th><th>Recall@3</th><th>Recall@5</th><th>MRR@10</th>
            <th>Missed exclusions (top 5)</th><th>p50 latency</th></tr></thead>
          <tbody>{retrievalRows.map(([name, m]) => m.status === "measured" ? (
            <tr key={name}><td>{name}</td><td>{score(m.recall_at_1)}</td><td>{score(m.recall_at_3)}</td>
              <td>{score(m.recall_at_5)}</td><td>{score(m.mrr_at_10)}</td>
              <td>{m.missed_exclusions_at_5} / {m.queries_with_exclusions}</td>
              <td>{m.latency_ms_p50?.toFixed(1)} ms</td></tr>
          ) : <tr key={name}><td>{name}</td><td colSpan={6}>Not measured: {m.status}</td></tr>)}</tbody>
        </table></div>
      </section>
    </>
  );
}
