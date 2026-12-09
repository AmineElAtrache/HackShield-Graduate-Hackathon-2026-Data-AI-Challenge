import Image from "next/image";
import Link from "next/link";

import {
  benchmarkMetrics,
  illustratedDamage,
} from "../lib/dashboard-data";
import { Icon } from "./icons";

export function DashboardStats() {
  const { completed, automatic, automation_coverage, latency_ms } = benchmarkMetrics;
  const metrics = [
    {
      label: "Total Claims",
      value: completed.toLocaleString("en-US"),
      caption: "Public benchmark",
      icon: "car",
      color: "purple",
    },
    {
      label: "Automatic Routing",
      value: `${Math.round(automation_coverage * 100)}%`,
      caption: `${automatic} of ${completed} claims`,
      icon: "check",
      color: "green",
    },
    {
      label: "Avg. Processing",
      value: `${(latency_ms.mean / 1000).toFixed(2)} s`,
      caption: "With offline verifier",
      icon: "clock",
      color: "orange",
    },
  ] as const;

  return (
    <div className="dashboard-stats">
      {metrics.map(({ label, value, caption, icon, color }) => (
        <div className="dashboard-stat dashboard-card" key={label}>
          <span className={`stat-icon stat-icon-${color}`} aria-hidden="true">
            <Icon name={icon} size={26} />
          </span>
          <dl className="stat-content">
            <dt className="stat-label">{label}</dt>
            <dd className="stat-value">{value}</dd>
            <dd className="stat-caption">{caption}</dd>
          </dl>
        </div>
      ))}
    </div>
  );
}

export function DashboardInsights() {
  return (
    <aside className="dashboard-insights" aria-label="Illustrative damage analysis">
      <div className="analysis-overview">
        <div className="analysis-status">
          <span className="analysis-status-icon" aria-hidden="true">
            <Icon name="check" size={25} />
          </span>
          <div>
            <h2>Sample Analysis Complete</h2>
            <p>Illustration · 2 damage regions</p>
          </div>
        </div>

        <section className="detected-card dashboard-card" aria-labelledby="detected-damages">
          <div className="analysis-heading">
            <h2 id="detected-damages">Detected Damages</h2>
            <Link href="/?tab=evidence#evidence">View Details <Icon name="arrow-right" size={16} /></Link>
          </div>
          <ul className="damage-list">
            {illustratedDamage.map((damage) => (
              <li className="damage-row" key={damage.id}>
                <div className={`damage-thumb damage-thumb-${damage.id}`}>
                  <Image src="/damage-sample.webp" alt="" width={116} height={86} unoptimized />
                </div>
                <div>
                  <strong className="damage-type">
                    <span className={`damage-dot damage-dot-${damage.id}`} aria-hidden="true" />
                    {damage.name}
                  </strong>
                  <p className="damage-detail">{damage.location}</p>
                </div>
              </li>
            ))}
          </ul>
          <div className="damage-summary">
            <span className="summary-icon" aria-hidden="true"><Icon name="sparkles" size={18} /></span>
            <div>
              <h3>Damage Summary</h3>
              <p>A visible dent and horizontal paint scratches affect the rear door panel. The highlighted regions show how damage evidence can be presented for review.</p>
            </div>
          </div>
        </section>
      </div>

      <section className="claim-actions dashboard-card" aria-labelledby="claim-actions-heading">
        <h2 id="claim-actions-heading">
          <span className="claim-action-icon" aria-hidden="true"><Icon name="bolt" size={21} /></span>
          Claim Actions
        </h2>
        <ul className="claim-actions-list">
          <li><Icon name="check" size={16} /> Inspect highlighted damage</li>
          <li><Icon name="check" size={16} /> Compare source evidence</li>
          <li><Icon name="check" size={16} /> Open a claim for evaluation</li>
        </ul>
        <Link className="claim-actions-button button primary" href="/#new-claim">
          Start a Claim <Icon name="arrow-right" size={17} />
        </Link>
      </section>
    </aside>
  );
}
