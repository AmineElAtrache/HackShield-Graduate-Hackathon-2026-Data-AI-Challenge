import Link from "next/link";
import { DamagePreview } from "./damage-preview";
import { Icon } from "./icons";
import { benchmarkMetrics } from "../lib/dashboard-data";

const tabs = [
  { key: "results", label: "Results" },
  { key: "mask", label: "Segmentation Mask" },
  { key: "evidence", label: "Evidence" },
] as const;

export default function ResultsPanel({ tab, fixture }: { tab?: string; fixture?: string }) {
  const activeTab = tabs.find(({ key }) => key === tab)?.key ?? "results";
  const metrics = benchmarkMetrics;

  return (
    <section className="dashboard-card dashboard-results" id="sample-results" aria-label="Example analysis results">
      <nav className="dashboard-tabbar" id="evidence" aria-label="Damage preview">
        {tabs.map(({ key, label }) => (
          <Link
            key={key}
            href={{ pathname: "/", query: { ...(fixture ? { fixture } : {}), ...(key === "results" ? {} : { tab: key }) } }}
            scroll={false}
            className={key === activeTab ? "dashboard-tab active" : "dashboard-tab"}
            aria-current={key === activeTab ? "page" : undefined}
          >{label}</Link>
        ))}
      </nav>
      <div className="dashboard-results-grid">
        {activeTab === "evidence" ? (
          <div className="sample-evidence" id="agent-console">
            <h3>EvidenceStore</h3>
            <p>Run a synthetic claim to inspect each document span, policy citation, and verification receipt.</p>
            <Link className="dashboard-outline" href="/reviews">Open saved review cases <Icon name="arrow-right" size={16} /></Link>
          </div>
        ) : <DamagePreview variant={activeTab === "mask" ? "mask" : "bounds"} />}
        <div className="dashboard-benchmark" id="benchmark">
          <div className="benchmark-heading">
            <span className="benchmark-icon"><Icon name="analytics" size={19} /></span>
            <h3>Model Performance</h3>
            <span className="benchmark-label">Fixture benchmark</span>
          </div>
          <p className="benchmark-name">Offline verifier</p>
          <p className="benchmark-caption">Measured on public synthetic claims</p>
          <dl className="benchmark-metrics" id="analytics">
            <div><dt>Matched routes</dt><dd>{Math.round(metrics.joint_decision_route_accuracy * metrics.attempted)} / {metrics.attempted}</dd></div>
            <div><dt>Valid references</dt><dd>{metrics.citations.resolved} / {metrics.citations.cited}</dd></div>
            <div><dt>p95 latency</dt><dd>{(metrics.latency_ms.p95 / 1000).toFixed(2)}s</dd></div>
          </dl>
          <Link className="dashboard-outline benchmark-link" href="/benchmark">View Benchmark <Icon name="arrow-right" size={16} /></Link>
        </div>
      </div>
    </section>
  );
}
