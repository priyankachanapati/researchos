import { Fragment } from "react";

const CITE = /\[(\d+(?:,\s*\d+)*)\]/g;

/** Prose with numbered citations turned into links to the reference list (`#ref-n`). */
export function ReportText({ text }: { text: string }) {
  const paragraphs = text.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
  return (
    <>
      {paragraphs.map((p, i) => {
        const parts: (string | { nums: number[] })[] = [];
        let last = 0;
        for (const m of p.matchAll(CITE)) {
          parts.push(p.slice(last, m.index));
          parts.push({ nums: m[1].split(",").map((n) => Number(n.trim())) });
          last = (m.index ?? 0) + m[0].length;
        }
        parts.push(p.slice(last));
        return (
          <p key={i} className="mb-3 leading-relaxed">
            {parts.map((part, j) =>
              typeof part === "string" ? (
                <Fragment key={j}>{part}</Fragment>
              ) : (
                <span key={j} className="whitespace-nowrap">
                  [
                  {part.nums.map((n, k) => (
                    <Fragment key={n}>
                      {k > 0 && ", "}
                      <a href={`#ref-${n}`} className="text-primary underline-offset-2 hover:underline" aria-label={`Reference ${n}`}>
                        {n}
                      </a>
                    </Fragment>
                  ))}
                  ]
                </span>
              ),
            )}
          </p>
        );
      })}
    </>
  );
}
