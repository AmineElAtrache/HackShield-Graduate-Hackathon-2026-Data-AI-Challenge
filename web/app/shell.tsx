"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore, type FormEvent, type ReactNode } from "react";
import { Icon, type IconName } from "./icons";
import { fixtureIds, type ReviewItem } from "../lib/contracts";

const navigation: { label: string; href: string; icon: IconName }[] = [
  { label: "Dashboard", href: "/", icon: "dashboard" },
  { label: "New Claim", href: "/#new-claim", icon: "camera" },
  { label: "Claims", href: "/reviews", icon: "claims" },
  { label: "EvidenceStore", href: "/?tab=evidence#evidence", icon: "evidence" },
  { label: "Analytics", href: "/#analytics", icon: "analytics" },
  { label: "Model Benchmark", href: "/benchmark", icon: "benchmark" },
  { label: "Agent Console", href: "/?tab=evidence#agent-console", icon: "console" },
  { label: "Settings", href: "/#settings", icon: "settings" },
];

function listenToHash(update: () => void) {
  window.addEventListener("hashchange", update);
  window.addEventListener("popstate", update);
  return () => {
    window.removeEventListener("hashchange", update);
    window.removeEventListener("popstate", update);
  };
}

function BrandMark() {
  return (
    <svg aria-hidden="true" viewBox="0 0 64 76" width="64" height="76" className="brand-shield">
      <defs>
        <linearGradient id="brand-stroke" x1="0" x2="1" y1="0" y2=".65">
          <stop stopColor="#62b3ff"/><stop offset=".49" stopColor="#4d64f4"/><stop offset="1" stopColor="#4a29c9"/>
        </linearGradient>
        <linearGradient id="brand-car" x1="0" y1="0" x2="1" y2="1">
          <stop stopColor="#66b4ff"/><stop offset="1" stopColor="#4936f9"/>
        </linearGradient>
      </defs>
      <path fill="#15223b" stroke="url(#brand-stroke)" strokeWidth="7" strokeLinejoin="round"
        d="M32 4C24 7 13 8 5 14v22c0 16 14 28 27 35 13-7 27-19 27-35V14C51 8 40 7 32 4Z"/>
      <path fill="url(#brand-car)" d="m15 39 4-12c1-3 3-4 6-4h14c3 0 5 1 6 4l4 12 2 3v10h-8v-5H21v5h-8V42l2-3Z"/>
      <path fill="#15223b" d="m22 28-3 9h26l-3-9zM17 40l8 1v4h-8zm22 1 8-1v5h-8z"/>
      <path fill="#7899ff" d="M10 33h7v4h-7zm37 0h7v4h-7z"/>
    </svg>
  );
}

function ClaimSearch({ reviews }: { reviews: ReviewItem[] }) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState(false);
  const term = query.trim().toLowerCase();
  const entries = [
    ...fixtureIds.map((id) => ({ label: id + " · Example", href: "/?fixture=" + id + "#new-claim" })),
    ...reviews.map(({ run_id, claim_id }) => ({ label: claim_id + " · " + run_id.slice(0, 8), href: "/claims/" + run_id })),
    ...navigation,
  ];
  const matches = /^[a-f0-9]{32}$/.test(term)
    ? [{ label: "Open saved run " + term, href: "/claims/" + term }]
    : entries.filter(({ label }) => label.toLowerCase().includes(term)).slice(0, 6);
  const visible = expanded && term.length > 0;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!term || !matches[0]) return;
    router.push(matches[0].href);
    setExpanded(false);
  }

  return (
    <form className="shell-search" role="search" onSubmit={submit} onBlur={(event) => {
      if (!event.currentTarget.contains(event.relatedTarget)) setExpanded(false);
    }} onKeyDown={(event) => {
      if (event.key === "Escape") setExpanded(false);
    }}>
      <Icon name="search" size={25} />
      <input aria-label="Search claims or reference IDs" type="search" value={query}
        placeholder="Search claims or reference IDs..."
        aria-controls={visible ? "shell-search-results" : undefined}
        onFocus={() => setExpanded(true)} onChange={(event) => {
          setQuery(event.target.value);
          setExpanded(true);
        }} />
      {visible ? (
        <ul id="shell-search-results" className="shell-popup shell-search-results">
          {matches.length ? matches.map(({ label, href }) => (
            <li key={href}><Link href={href} onClick={() => setExpanded(false)}>{label}</Link></li>
          )) : <li className="shell-popup-empty">No matching claims or sections</li>}
        </ul>
      ) : null}
    </form>
  );
}

export default function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const hash = useSyncExternalStore(listenToHash, () => window.location.hash, () => "");
  const [selection, setSelection] = useState<{ href: string; priorHash: string } | null>(null);
  const [reviews, setReviews] = useState<ReviewItem[] | null>(null);
  const [apiState, setApiState] = useState<"checking" | "online" | "offline">("checking");

  useEffect(() => {
    const controller = new AbortController();
    const refresh = async () => {
      try {
        const response = await fetch("/api/reviews", { cache: "no-store", signal: controller.signal });
        if (!response.ok) throw new Error("Review service unavailable");
        const result: { reviews: ReviewItem[] } = await response.json();
        if (controller.signal.aborted) return;
        setReviews(result.reviews);
        setApiState("online");
      } catch {
        if (controller.signal.aborted) return;
        setReviews(null);
        setApiState("offline");
      }
    };
    void refresh();
    window.addEventListener("focus", refresh);
    return () => {
      controller.abort();
      window.removeEventListener("focus", refresh);
    };
  }, [pathname]);

  useEffect(() => {
    const resetSelection = () => setSelection(null);
    return listenToHash(resetSelection);
  }, []);

  const active = pathname.startsWith("/claims/") || pathname === "/reviews"
    ? "/reviews"
    : pathname === "/"
      ? selection?.priorHash === hash ? selection.href : hash || "/"
      : pathname;
  const pending = reviews?.filter(({ status }) => status === "pending") ?? [];

  return (
    <div className="vc-shell">
      <aside className="vc-sidebar">
        <Link className="vc-brand" href="/" onClick={() => setSelection(null)}>
          <BrandMark />
          <span><strong>VeriClaim</strong><small>AI-Powered Insurance<br />Claim Intelligence</small></span>
        </Link>
        <nav className="vc-nav" aria-label="Main navigation">
          {navigation.map(({ label, href, icon }) => {
            const targetHash = href.split("#")[1];
            const current = active === href || (targetHash && active === "#" + targetHash);
            return (
              <Link key={href} href={href} title={label} aria-current={current ? (targetHash ? "location" : "page") : undefined}
                onNavigate={() => setSelection(href === "/" || targetHash ? { href, priorHash: hash } : null)}>
                <Icon name={icon} size={26} />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>
        <div className="vc-sidebar-footer">
          <div className="vc-system" data-state={apiState}>
            <span className="vc-system-dot" aria-hidden="true" />
            <div>
              <strong>{apiState === "online" ? "System Online" : apiState === "offline" ? "API Offline" : "Checking API"}</strong>
              <small>{apiState === "online" ? "Review service available" : apiState === "offline" ? "Local API unavailable" : "Checking local services"}</small>
            </div>
          </div>
          <div className="vc-powered">
            <span>Powered by</span>
            <strong>YOLO · Qwen · VeriClaim</strong>
            <svg viewBox="0 0 250 81" preserveAspectRatio="none" aria-hidden="true">
              <path d="M0 61c28-32 52 16 83 13s48-35 72-27 35 9 56-19 28-16 39-11v64H0Z" fill="currentColor" opacity=".26"/>
              <path d="M0 61c28-32 52 16 83 13s48-35 72-27 35 9 56-19 28-16 39-11" fill="none" stroke="currentColor" strokeWidth="4"/>
            </svg>
          </div>
        </div>
      </aside>
      <div className="vc-workspace">
        <header className="vc-topbar">
          <ClaimSearch reviews={reviews ?? []} />
          <details className="shell-menu" name="vericlaim-topbar">
            <summary className="shell-notifications" aria-label={pending.length ? "Review notifications, " + pending.length + " pending" : "Review notifications"}>
              <Icon name="bell" size={30} />
              {pending.length ? <span aria-hidden="true">{pending.length > 99 ? "99+" : pending.length}</span> : null}
            </summary>
            <div className="shell-popup shell-notification-items">
              <strong>Review notifications</strong>
              {reviews === null ? <p>{apiState === "offline" ? "Review queue unavailable" : "Checking the review queue"}</p> : pending.length ? (
                <ul>{pending.slice(0, 4).map(({ run_id, claim_id }) => (
                  <li key={run_id}><Link href={"/claims/" + run_id}>{claim_id} needs review</Link></li>
                ))}</ul>
              ) : <p>No pending reviews</p>}
              <Link href="/reviews">Open review queue <Icon name="arrow-right" size={14} /></Link>
            </div>
          </details>
          <details className="shell-menu shell-profile" name="vericlaim-topbar">
            <summary className="shell-user" aria-label="Amine profile">
              <span className="shell-avatar" aria-hidden="true">A</span>
              <span className="shell-user-name"><strong>Amine</strong><small>Supervisor</small></span>
              <Icon name="chevron-down" size={17} />
            </summary>
            <div className="shell-popup shell-profile-items"><Link href="/#settings">Settings</Link></div>
          </details>
        </header>
        <main className="site-inner content">{children}</main>
      </div>
    </div>
  );
}
