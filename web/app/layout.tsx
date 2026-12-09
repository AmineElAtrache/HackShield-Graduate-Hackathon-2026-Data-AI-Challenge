import type { Metadata } from "next";
import Link from "next/link";
import "./styles.css";

export const metadata: Metadata = {
  title: { default: "VeriClaim", template: "%s | VeriClaim" },
  description: "Run synthetic insurance claims and review their evidence.",
};

export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>
        <header className="site-header">
          <div className="site-inner">
            <Link className="wordmark" href="/">
              <span className="logomark" aria-hidden="true">✓</span>
              VeriClaim
            </Link>
            <nav aria-label="Main navigation">
              <Link href="/">New claim</Link>
              <Link href="/reviews">Review queue</Link>
            </nav>
          </div>
        </header>
        <main className="site-inner content">{children}</main>
      </body>
    </html>
  );
}
