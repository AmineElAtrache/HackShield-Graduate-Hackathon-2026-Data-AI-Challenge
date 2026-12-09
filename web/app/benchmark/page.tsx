import Link from "next/link";
import { benchmarkCases, benchmarkMetrics } from "../../lib/dashboard-data";

export const metadata = { title: "Model benchmark" };

export default function BenchmarkPage() {
  const metrics = benchmarkMetrics;
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Model Benchmark</h1>
          <p>Public synthetic claim evaluation with offline container verification.</p>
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
    </>
  );
}
