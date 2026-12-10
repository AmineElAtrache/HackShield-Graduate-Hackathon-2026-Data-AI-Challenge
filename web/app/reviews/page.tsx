import Link from "next/link";
import { formatTime, routeLabels, words, type ReviewItem } from "../../lib/contracts";
import { readApi } from "../../lib/server-api";

export const metadata = { title: "Review queue" };

export default async function ReviewsPage() {
  const { reviews } = await readApi<{ reviews: ReviewItem[] }>("/api/reviews");

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>Review queue</h1>
          <p>Open a case to inspect its evidence and record a request for additional information.</p>
        </div>
        <Link className="button secondary" href="/">Evaluate a claim</Link>
      </div>
      <section className="panel queue-panel" aria-label="Claims for review">
        {reviews.length ? (
          <div className="table-wrap">
            <table>
              <thead><tr><th scope="col">Claim</th><th scope="col">Route</th><th scope="col">Status</th><th scope="col">Saved</th></tr></thead>
              <tbody>
                {reviews.map((review) => (
                  <tr key={review.run_id}>
                    <td><Link href={"/claims/" + encodeURIComponent(review.run_id)}>{review.claim_id}</Link></td>
                    <td><span className={"status " + review.route}>{routeLabels[review.route]}</span></td>
                    <td className="review-status">{words(review.status)}</td>
                    <td><time dateTime={review.created_at}>{formatTime(review.created_at)}</time></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state">
            <h2>No cases in the queue</h2>
            <p>Cases routed to human or fraud review will appear here.</p>
          </div>
        )}
      </section>
    </>
  );
}
