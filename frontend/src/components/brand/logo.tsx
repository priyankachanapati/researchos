import { cn } from "@/lib/utils";

/** ResearchOS mark: eight stage nodes on an orbit around a core — the agent pipeline. */
export function LogoMark({ className }: { className?: string }) {
  const nodes = Array.from({ length: 8 }, (_, i) => {
    const a = (i / 8) * Math.PI * 2 - Math.PI / 2;
    return { x: 12 + Math.cos(a) * 8.5, y: 12 + Math.sin(a) * 8.5 };
  });
  return (
    <svg viewBox="0 0 24 24" aria-hidden className={cn("size-6", className)}>
      <circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" strokeOpacity=".25" strokeWidth="1" />
      {nodes.map((n, i) => (
        <circle key={i} cx={n.x} cy={n.y} r={i === 0 ? 1.9 : 1.3} fill="currentColor" opacity={i === 0 ? 1 : 0.55} />
      ))}
      <circle cx="12" cy="12" r="3" fill="currentColor" />
    </svg>
  );
}

export function Wordmark({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2 font-semibold tracking-tight", className)}>
      <LogoMark className="text-primary" />
      <span>
        Research<span className="text-primary">OS</span>
      </span>
    </span>
  );
}
