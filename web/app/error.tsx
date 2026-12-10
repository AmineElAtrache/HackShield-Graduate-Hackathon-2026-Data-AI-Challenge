"use client";

export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <section className="panel empty-state" role="alert">
      <h1>Could not load this page</h1>
      <p>Check that the local VeriClaim API is running.</p>
      <button className="button primary" onClick={reset}>Try again</button>
    </section>
  );
}
