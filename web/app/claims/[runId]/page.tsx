import Link from "next/link";
import { notFound } from "next/navigation";
import { formatPayout, formatTime, retrievalMethodLabels, routeLabels, words, type ClaimRun } from "../../../lib/contracts";
import { BackendError, readApi } from "../../../lib/server-api";
import PhotoEvidence from "./photo-evidence";
import ReviewForm from "./review-form";
import VoiceNote, { type AmbiguousAmountUnit, type ExchangeRate, type StatementFact, type StatementTurn } from "./voice-note";

export const metadata = { title: "Claim detail" };

const scopeDescriptions = {
  compatible: "The photo and estimate support a compatible repair scope.",
  unrelated: "The estimate covers work outside this incident’s scope.",
  uncertain: "The relationship between the photo and estimate is uncertain.",
  insufficient: "The available evidence is insufficient to assess the repair scope.",
};

async function loadRun(path: string) {
  try {
    return await readApi<ClaimRun>(path);
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
}

export default async function ClaimPage({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  const path = "/api/claims/" + encodeURIComponent(runId);
  const [run, letter] = await Promise.all([
    loadRun(path),
    readApi<{ draft: string }>(path + "/letter").catch(() => null),
  ]);

  const { decision, evidence_store: store, document, photo, review, semantic_assessment: assessment, retrieval } = run;
  const statement = store.evidences.find((item) => item.evidence_id === "ev-audio-statement");
  const formDate = store.evidences.find((item) => item.evidence_id === "ev-form-incident")?.attributes.incident_date;
  const evidenceIds = new Map<string, string>();
  for (const item of store.evidences) {
    evidenceIds.set(item.evidence_id, item.evidence_id);
    const clause = item.attributes.clause_id;
    if (typeof clause === "string") evidenceIds.set(clause, item.evidence_id);
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <p className="breadcrumbs"><Link href="/reviews">Review queue</Link> <span aria-hidden="true">/</span> Claim detail</p>
          <h1>{decision.claim_id}</h1>
          {run.predecessor_run_id && <Link href={"/claims/" + run.predecessor_run_id}>View original decision</Link>}
          {run.successor_run_id && <Link href={"/claims/" + run.successor_run_id}>View corrected decision</Link>}
          <p><time dateTime={run.created_at}>{formatTime(run.created_at)}</time> · {words(decision.profile)}</p>
        </div>
        <span className={"status " + decision.route}>{routeLabels[decision.route]}</span>
      </div>

      <section className="panel decision-panel" aria-labelledby="decision-heading">
        <h2 id="decision-heading">Decision</h2>
        {run.verification ? (
          <p className="field-help">
            {run.verification.isolation === "container" ? "Verified in an offline container" : "Verified in a local process"}
          </p>
        ) : null}
        {decision.snapshot_id ? (
          <details className="attributes">
            <summary>Evidence snapshot ID</summary>
            <code className="break-all">{decision.snapshot_id}</code>
          </details>
        ) : null}
        {run.model_stages && Object.keys(run.model_stages).length > 0 ? (
          <ul className="reasons" aria-label="Model stage outcomes">
            {Object.entries(run.model_stages).map(([stage, status]) => (
              <li key={stage}>{words(stage)} · {words(status)}</li>
            ))}
          </ul>
        ) : null}
        {run.proposal_rejection_reason ? (
          <p>Verifier rejected the proposal · {words(run.proposal_rejection_reason)}</p>
        ) : null}
        {run.model_calls?.length ? (
          <details className="attributes">
            <summary>Model calls ({run.model_calls.length})</summary>
            <div className="table-wrap">
              <table>
                <thead><tr><th>Stage</th><th>Model</th><th>Worker</th><th>Provider result</th>
                  <th>Duration</th><th>Input / output tokens</th></tr></thead>
                <tbody>{run.model_calls.map((call, index) => (
                  <tr key={index}><td>{words(call.stage)}</td><td>{call.model}</td>
                    <td>{words(call.isolation)}</td><td>{words(call.status)}</td>
                    <td>{(call.duration_ms / 1000).toFixed(2)} s</td>
                    <td>{call.prompt_tokens ?? "—"} / {call.completion_tokens ?? "—"}</td></tr>
                ))}</tbody>
              </table>
            </div>
          </details>
        ) : null}
        <p>{decision.explanation}</p>
        <dl className="metrics">
          <div><dt>Coverage</dt><dd>{words(decision.decision)}</dd></div>
          <div><dt>Eligible payout</dt><dd>{decision.eligible_amount_cents === null ? "—" : formatPayout(decision.eligible_amount_cents)}</dd></div>
          <div><dt>Fraud risk</dt><dd>{words(decision.fraud_risk)} <span className="risk-score">({decision.fraud_score.toFixed(2)})</span></dd></div>
        </dl>
        {decision.route_reasons.length ? (
          <ul className="reasons" aria-label="Routing reasons">{decision.route_reasons.map((reason) => <li key={reason}>{words(reason)}</li>)}</ul>
        ) : null}
        {decision.citations.length ? (
          <div className="citations">
            <strong>Citations</strong>
            {decision.citations.map((citation) => {
              const id = evidenceIds.get(citation);
              return id ? <a key={citation} href={"#" + id}>{citation}</a> : <span key={citation}>{citation}</span>;
            })}
          </div>
        ) : null}
      </section>

      <div className="detail-grid">
        <section className="panel evidence-panel" aria-labelledby="evidence-heading">
          <div className="section-heading">
            <h2 id="evidence-heading">Source evidence</h2>
            {document ? (
              <a className="button secondary" href={path + "/attachments/" + encodeURIComponent(document.attachment_id)} download>Download PDF</a>
            ) : null}
          </div>
          {document?.reason ? <p className="field-help">Estimate: {words(document.reason)}</p> : null}
          {photo ? <PhotoEvidence claimPath={path} photo={photo} /> : null}
          {store.consistency.issues.length ? (
            <ul className="reasons" aria-label="Evidence issues">{store.consistency.issues.map((issue) => <li key={issue}>{words(issue)}</li>)}</ul>
          ) : null}
          {store.evidences.length > 0 ? (
            <ul className="evidence-list">
              {store.evidences.map((item) => (
                <li key={item.evidence_id} id={item.evidence_id}>
                  <div className="evidence-id"><strong>{item.evidence_id}</strong><span>{item.source_type}</span></div>
                  <p>{item.claim}</p>
                  <p className="source-ref">{item.source_ref}</p>
                  <details className="attributes">
                    <summary>Evidence attributes</summary>
                    <pre>{JSON.stringify(item.attributes, null, 2)}</pre>
                  </details>
                </li>
              ))}
            </ul>
          ) : <p className="muted">No evidence was saved for this run.</p>}
        </section>

        <div className="sidebar">
          {run.audio && statement ? (
            <VoiceNote
              src={path + "/attachments/" + encodeURIComponent(run.audio.attachment_id)}
              status={String(statement.attributes.status)}
              turns={statement.attributes.turns as StatementTurn[]}
              facts={statement.attributes.facts as StatementFact[]}
              conflicts={statement.attributes.conflicts as string[]}
              unclearDates={(statement.attributes.unclear_date_turn_ids as number[] | undefined) ?? []}
              exchangeRate={statement.attributes.exchange_rate as ExchangeRate | undefined}
              ambiguousAmounts={(statement.attributes.ambiguous_amount_units as AmbiguousAmountUnit[] | undefined) ?? []}
              runId={runId}
              revision={review && review.status !== "superseded" ? review.revision : null}
              formDate={typeof formDate === "string" ? formDate : null}
            />
          ) : null}
          {assessment ? (
            <section className="panel" aria-labelledby="assessment-heading">
              <h2 id="assessment-heading">Semantic assessment</h2>
              <p>{scopeDescriptions[assessment.scope_relation]}</p>
              {assessment.material_conflicts.length ? (
                <ul className="reasons" aria-label="Material conflicts">
                  {assessment.material_conflicts.map((conflict) => <li key={conflict}>{words(conflict)}</li>)}
                </ul>
              ) : null}
              <div className="citations">
                <strong>Scope and clauses</strong>
                {[...assessment.scope_evidence_ids, ...assessment.applicable_clause_ids].map((citation) => {
                  const id = evidenceIds.get(citation);
                  return id ? <a key={citation} href={"#" + id}>{citation}</a> : <span key={citation}>{citation}</span>;
                })}
              </div>
            </section>
          ) : null}
          {retrieval ? (
            <section className="panel" aria-labelledby="retrieval-heading">
              <h2 id="retrieval-heading">Retrieved clauses</h2>
              <p className="field-help">
                {retrievalMethodLabels[retrieval.method]}, top {retrieval.top_k} of the extended synthetic policy
                {retrieval.method !== retrieval.requested_method ? " (E5 unavailable, BM25 only)" : ""}.
              </p>
              {retrieval.status === "retrieval_miss" ? (
                <p>Retrieval missed {retrieval.missing_clause_ids.join(", ")}. The model read the five starter clauses instead.</p>
              ) : <p>The model read only these excerpts.</p>}
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Rank</th><th>Clause</th><th>BM25</th><th>E5</th></tr></thead>
                  <tbody>{retrieval.hits.map((hit) => (
                    <tr key={hit.clause_id}>
                      <td>{hit.rank}</td>
                      <td><strong>{hit.clause_id}</strong> {hit.title}</td>
                      <td>{hit.bm25_rank ?? "—"}</td>
                      <td>{hit.dense_rank ?? "—"}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            </section>
          ) : null}
          {review ? (
            <section className="panel" aria-labelledby="review-heading">
              <h2 id="review-heading">Review</h2>
              {review.status === "pending" ? (
                <ReviewForm key={review.revision} runId={runId} revision={review.revision} />
              ) : review.status === "evidence_requested" ? (
                <><p className="review-complete">Evidence requested</p>
                  <ReviewForm key={review.revision} runId={runId} revision={review.revision} replace /></>
              ) : <p className="review-complete">Superseded by a verified rerun</p>}
              {review.events.length ? (
                <ol className="history">
                  {review.events.map((event) => (
                    <li key={event.revision}>
                      <strong>{words(event.action)}</strong>
                      <p>{event.reason}</p>
                      <small>{words(event.actor)} · <time dateTime={event.created_at}>{formatTime(event.created_at)}</time></small>
                    </li>
                  ))}
                </ol>
              ) : null}
            </section>
          ) : null}

          <section className="panel" aria-labelledby="letter-heading">
            <h2 id="letter-heading">Draft letter</h2>
            {letter ? <pre className="draft">{letter.draft}</pre> : <p className="muted">Draft letter is unavailable.</p>}
          </section>
        </div>
      </div>
    </>
  );
}
