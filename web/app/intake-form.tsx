"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

const fixtureIds = ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"];

const inputErrors: Record<number, string> = {
  413: "This estimate exceeds the upload limit.",
  415: "Choose a PDF estimate.",
  422: "Check the case selection and estimate, then try again.",
};

export default function IntakeForm() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function evaluate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    const fields = new FormData(event.currentTarget);
    const payload = { fixture_id: fields.get("fixture_id") };
    const estimate = fields.get("estimate");

    try {
      let response: Response;
      if (estimate instanceof File && estimate.name.length > 0) {
        const upload = new FormData();
        upload.set("claim_json", JSON.stringify(payload));
        upload.set("estimate", estimate);
        response = await fetch("/api/claims/upload", { method: "POST", body: upload });
      } else {
        response = await fetch("/api/claims", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
      }

      if (!response.ok) {
        throw new Error(inputErrors[response.status] ?? "Evaluation failed. Check that the local API is running.");
      }
      const location = response.headers.get("Location");
      const runId = response.headers.get("X-Run-Id") ?? location?.split("/").pop();
      if (!runId) {
        throw new Error("The API did not return a saved run identifier.");
      }
      router.push("/claims/" + encodeURIComponent(runId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not evaluate this claim.");
      setBusy(false);
    }
  }

  return (
    <form className="intake-form" onSubmit={evaluate} aria-busy={busy}>
      <label htmlFor="fixture">Synthetic claim</label>
      <select id="fixture" name="fixture_id" disabled={busy}>
        {fixtureIds.map((id) => <option key={id} value={id}>{id}</option>)}
      </select>
      <label htmlFor="estimate">Replacement estimate <span className="optional">Optional</span></label>
      <input id="estimate" name="estimate" type="file" accept="application/pdf,.pdf" aria-describedby="estimate-help" disabled={busy} />
      <p className="field-help" id="estimate-help">Upload a synthetic PDF up to 5 MB, or use the bundled estimate.</p>
      {error ? <p role="alert" className="form-error">{error}</p> : null}
      <button className="button primary" type="submit" disabled={busy}>{busy ? "Evaluating…" : "Run evaluation"}</button>
    </form>
  );
}
