"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

export default function ReviewForm({ runId, revision, replace = false }: {
  runId: string; revision: number; replace?: boolean;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function requestEvidence(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const reason = String(form.get("reason") ?? "").trim();
    if (!reason) {
      setMessage("Enter a reason for the review action.");
      return;
    }
    setMessage("");
    setBusy(true);

    try {
      form.set("expected_revision", String(revision));
      const path = "/api/reviews/" + encodeURIComponent(runId);
      const response = replace
        ? await fetch(path + "/estimate", { method: "POST", body: form })
        : await fetch(path + "/actions", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ action: "request_more_evidence", reason, expected_revision: revision }),
          });
      if (response.status === 409) {
        setMessage("This review was already updated. Refreshing the case.");
        router.refresh();
      } else if (!response.ok) {
        setMessage("Could not save this action. Check the submission and try again.");
      } else if (replace) {
        const nextRun = response.headers.get("X-Run-Id");
        if (!nextRun) throw new Error("Missing replacement run ID");
        router.push("/claims/" + encodeURIComponent(nextRun));
        return;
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
      {replace && <label>Corrected estimate (PDF, up to 5 MiB)
        <input type="file" name="estimate" accept="application/pdf" required disabled={busy} />
      </label>}
      <label htmlFor="reason">{replace ? "Reason for replacing the estimate" : "Reason for requesting more evidence"}</label>
      <textarea id="reason" name="reason" rows={4} required maxLength={1000} disabled={busy} />
      <button className="button primary" type="submit" disabled={busy}>{busy ? "Recording…" :
        replace ? "Verify corrected estimate" : "Request more evidence"}</button>
      {message ? <p role="status">{message}</p> : null}
    </form>
  );
}
