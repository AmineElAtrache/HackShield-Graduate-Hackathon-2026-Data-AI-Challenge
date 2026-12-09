"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

export default function ReviewForm({ runId, revision }: { runId: string; revision: number }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function requestEvidence(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const reason = String(new FormData(event.currentTarget).get("reason") ?? "").trim();
    if (!reason) {
      setMessage("Enter a reason for requesting more evidence.");
      return;
    }
    setMessage("");
    setBusy(true);

    try {
      const response = await fetch("/api/reviews/" + encodeURIComponent(runId) + "/actions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "request_more_evidence", reason, expected_revision: revision }),
      });
      if (response.status === 409) {
        setMessage("This review was already updated. Refreshing the case.");
        router.refresh();
      } else if (!response.ok) {
        setMessage("Could not record the request. Try again.");
      } else {
        setMessage("Evidence request recorded. Refreshing the case.");
        router.refresh();
        return;
      }
    } catch {
      setMessage("Could not reach the local API. Try again.");
    }
    setBusy(false);
  }

  return (
    <form className="review-form" onSubmit={requestEvidence} aria-busy={busy}>
      <label htmlFor="reason">Reason for requesting more evidence</label>
      <textarea id="reason" name="reason" rows={4} required maxLength={500} disabled={busy} />
      <button className="button primary" type="submit" disabled={busy}>{busy ? "Recording…" : "Request more evidence"}</button>
      {message ? <p role="status">{message}</p> : null}
    </form>
  );
}
