import type { ReactNode } from "react";

const glyphs = {
  dashboard: <><path d="M3 10.6 12 3l9 7.6"/><path d="M5 9v11h5v-6h4v6h5V9" fill="currentColor"/></>,
  camera: <><path d="M3 7h4l2-3h6l2 3h4v13H3z"/><circle cx="12" cy="13" r="3.5"/></>,
  claims: <><path d="M9 4H5v17h14V4h-4M8 4V2h8v4H8zM8 10h8M8 14h8M8 18h5"/></>,
  evidence: <><path d="M3 13h6v8H3zM15 11h6v10h-6zM5.8 13V8l6.2 2 5.8-5.5"/><circle cx="18" cy="4" r="2"/></>,
  analytics: <><path d="M4 21v-5M10 21v-8M16 21v-6M21 21V8M3 13l6-5 5 2 6-6M16 4h4v4"/></>,
  benchmark: <><rect x="5" y="5" width="14" height="14" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 2v3m6-3v3m-6 14v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/></>,
  console: <><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M7 8h10M7 12h10M7 16h10M9 6v4m6 0v4m-5 0v4"/></>,
  settings: <><path d="m10 3-1 3-3 1-3 3 2 2-1 3 3 2 3-1 2 5 3-1 1-3 3-1 2-3-2-2 1-3-3-2-2 1-2-4z"/><circle cx="12" cy="12" r="3"/></>,
  search: <><circle cx="10.6" cy="10.6" r="6.5"/><path d="m16 16 4.5 4.5"/></>,
  bell: <><path d="M5 18h14l-2-3v-4a5 5 0 0 0-10 0v4zM10 21a2 2 0 0 0 4 0M12 4V2"/></>,
  "chevron-down": <path d="m7 10 5 5 5-5"/>,
  car: <><path d="M4 11 6 6h12l2 5M3 12l2-1h14l2 1v7H3zM5 19v2m14-2v2"/><path d="M6 15h2m8 0h2"/></>,
  check: <path d="m5 12 4 4L19 6"/>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v6l4 3"/></>,
  upload: <><path d="M7 18H6a4 4 0 0 1-.8-7.9 6 6 0 0 1 11.6 0A4 4 0 0 1 18 18h-1M12 21V12m-3 3 3-3 3 3"/></>,
  image: <><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="9" r="1.5"/><path d="m4 18 6-5 3 3 3-4 5 6"/></>,
  expand: <path d="M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5"/>,
  "arrow-right": <path d="M4 12h15m-6-6 6 6-6 6"/>,
  activity: <path d="M2 12h5l3-8 4 16 3-8h5"/>,
  bolt: <path d="M13 2 4 14h7l-1 8 10-12h-7z" fill="currentColor" strokeWidth="1"/>,
  sparkles: <><path d="M9 2c1 5 3 7 8 8-5 1-7 3-8 8-1-5-3-7-8-8 5-1 7-3 8-8ZM19 13v8m-4-4h8M19 2v5m-2.5-2.5h5"/></>,
  close: <path d="m6 6 12 12M6 18 18 6"/>,
  menu: <path d="M4 6h16M4 12h16M4 18h16"/>,
  "check-circle": <><circle cx="12" cy="12" r="9"/><path d="m7 12 3.5 3.5L17 9"/></>,
  alert: <><path d="M12 3 2 21h20zM12 10v4"/><path d="M12 17h.01"/></>,
  file: <><path d="M5 2h9l5 5v15H5zM14 2v6h5M8 13h8m-8 4h8"/></>,
  "arrow-up": <path d="M12 20V5m-5 5 5-5 5 5"/>,
  "arrow-down": <path d="M12 4v15m-5-5 5 5 5-5"/>,
  shield: <path d="m12 2 9 4v6c0 5-5 9-9 10-4-1-9-5-9-10V6z"/>,
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof glyphs;

export function Icon({ name, size = 20, className }: { name: IconName; size?: number; className?: string }) {
  return (
    <svg aria-hidden="true" className={className} width={size} height={size} viewBox="0 0 24 24"
      fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
      {glyphs[name]}
    </svg>
  );
}
