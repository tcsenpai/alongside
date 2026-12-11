import type { Kind } from "./api";

/** Two pills side by side: you (amber) and someone else (lilac), watching the same thing. */
export function Mark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect x="7" y="6" width="7" height="20" rx="3.5" fill="var(--color-brand)" />
      <rect x="18" y="10" width="7" height="16" rx="3.5" fill="var(--color-mate)" />
    </svg>
  );
}

export function Wordmark({ size = 28 }: { size?: number }) {
  return (
    <span className="inline-flex items-center gap-2">
      <Mark size={size} />
      <span className="font-semibold tracking-tight lowercase" style={{ fontSize: size * 0.72 }}>Alongside</span>
    </span>
  );
}

const PATHS: Record<Kind, React.ReactNode> = {
  video: <><rect x="3" y="5" width="18" height="14" rx="3" /><path d="M10 9.5v5l4.5-2.5z" /></>,
  music: <><path d="M9 18V6l10-2v12" /><circle cx="6.5" cy="18" r="2.5" /><circle cx="16.5" cy="16" r="2.5" /></>,
  podcast: <><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></>,
  unknown: <circle cx="12" cy="12" r="8" />,
};

export function KindIcon({ kind, className = "" }: { kind: Kind; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className={className}>
      {PATHS[kind]}
    </svg>
  );
}
