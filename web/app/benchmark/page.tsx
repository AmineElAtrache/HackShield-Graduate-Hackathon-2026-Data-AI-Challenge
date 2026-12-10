import Link from "next/link";
import { benchmarkCases, benchmarkMetrics } from "../../lib/dashboard-data";
import comparison from "../../../results/claim-comparison.json";

export const metadata = { title: "Model benchmark" };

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
    </>
  );
}
