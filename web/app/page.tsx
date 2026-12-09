import Link from "next/link";
import IntakeForm from "./intake-form";

export default function IntakePage() {
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Evaluate a claim</h1>
          <p>Start from a synthetic claim and inspect the evidence behind its decision.</p>
        </div>
        <Link className="button secondary" href="/reviews">Open review queue <span aria-hidden="true">↗</span></Link>
      </div>
      <div className="intake-grid">
        <section className="panel" aria-labelledby="new-run">
          <h2 id="new-run">New evaluation</h2>
          <IntakeForm />
        </section>
        <aside className="panel companion" aria-labelledby="run-contents">
          <h2 id="run-contents">What the evaluation saves</h2>
          <ul className="steps">
            <li><strong>Decision and route</strong><span>Coverage, eligible payout and whether the case needs review.</span></li>
            <li><strong>Source evidence</strong><span>Cited findings, contract clauses and extracted estimate text.</span></li>
            <li><strong>Review history</strong><span>Requests for additional evidence stay with the saved run.</span></li>
          </ul>
        </aside>
      </div>
    </>
  );
}
