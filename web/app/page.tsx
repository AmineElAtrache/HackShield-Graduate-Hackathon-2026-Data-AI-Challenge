import Link from "next/link";
import { DashboardInsights, DashboardStats } from "./dashboard-insights";
import { Icon } from "./icons";
import IntakeForm from "./intake-form";
import ResultsPanel from "./results-panel";

export default async function DashboardPage({
  searchParams,
}: { searchParams: Promise<{ fixture?: string | string[]; tab?: string | string[] }> }) {
  const params = await searchParams;
  const fixture = typeof params.fixture === "string" ? params.fixture : undefined;
  const tab = typeof params.tab === "string" ? params.tab : undefined;
  return (
    <div className="vericlaim-dashboard">
      <section className="dashboard-welcome" aria-label="Dashboard overview">
        <div className="dashboard-greeting">
          <h1>Welcome back, Amine!</h1>
          <p>Turn vehicle damage into verified, trusted claims.</p>
        </div>
        <DashboardStats />
      </section>
      <div className="dashboard-columns">
        <div className="dashboard-workspace">
          <section id="new-claim" className="dashboard-card analyze-card" aria-labelledby="new-run">
            <div className="dashboard-card-heading">
              <span className="analyze-icon"><Icon name="camera" size={25} /></span>
              <div>
                <h2 id="new-run">Analyze New Claim</h2>
                <p>Upload evidence and run a verified claim evaluation.</p>
              </div>
              <Link href="#sample-results" className="dashboard-outline examples-link">
                <Icon name="image" size={17} /> View Examples
              </Link>
            </div>
            <IntakeForm key={fixture} fixtureId={fixture} />
          </section>
          <ResultsPanel tab={tab} fixture={fixture} />
        </div>
        <DashboardInsights />
      </div>
      <footer className="dashboard-footer" id="settings">
        <span>VeriClaim workspace</span>
        <a href="http://127.0.0.1:8000/docs">Local API settings</a>
      </footer>
    </div>
  );
}
