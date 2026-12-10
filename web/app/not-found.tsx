import Link from "next/link";

export default function NotFound() {
  return (
    <section className="panel empty-state">
      <h1>Case not found</h1>
      <p>Check the link or open a saved case from the review queue.</p>
      <Link className="button primary" href="/reviews">Open review queue</Link>
    </section>
  );
}
