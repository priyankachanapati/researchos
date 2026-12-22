import { Fragment, type ReactNode } from "react";
import { cn } from "@/lib/utils";

/**
 * A deliberately small Markdown renderer for documentation passages and grounded answers:
 * paragraphs, fenced code, bullet/numbered lists, headings-as-bold, inline `code` and **bold**.
 * No raw HTML is ever rendered (content is untrusted documentation text).
 *
 * `renderInline` lets callers inject elements (e.g. citation chips) at sentinel markers.
 */

export type Block =
  | { kind: "code"; lang: string; text: string }
  | { kind: "list"; ordered: boolean; items: string[] }
  | { kind: "heading"; text: string }
  | { kind: "paragraph"; text: string };

export function parseBlocks(source: string): Block[] {
  const lines = source.replace(/\r\n/g, "\n").split("\n");
  const blocks: Block[] = [];
  let para: string[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;

  const flushPara = () => {
    const text = para.join("\n").trim();
    if (text) blocks.push({ kind: "paragraph", text });
    para = [];
  };
  const flushList = () => {
    if (list) blocks.push({ kind: "list", ...list });
    list = null;
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = line.match(/^\s*```(\w[\w+-]*)?\s*$/);
    if (fence) {
      flushPara();
      flushList();
      const code: string[] = [];
      i++;
      // A closing fence may carry citation sentinels (a cited segment ending in code);
      // they are kept at the end of the code text for the caller, never displayed.
      let trailing = "";
      while (i < lines.length) {
        const close = lines[i].match(/^\s*```((?:\u0000\d+\u0000)*)\s*$/);
        if (close) {
          trailing = close[1];
          break;
        }
        code.push(lines[i++]);
      }
      blocks.push({ kind: "code", lang: fence[1] ?? "", text: code.join("\n") + trailing });
      continue;
    }
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (heading) {
      flushPara();
      flushList();
      blocks.push({ kind: "heading", text: heading[1] });
      continue;
    }
    const bullet = line.match(/^\s*(?:[-*+]|(\d+)[.)])\s+(.*)$/);
    if (bullet) {
      flushPara();
      const ordered = Boolean(bullet[1]);
      if (!list || list.ordered !== ordered) {
        flushList();
        list = { ordered, items: [] };
      }
      list.items.push(bullet[2]);
      continue;
    }
    if (!line.trim()) {
      flushPara();
      flushList();
      continue;
    }
    if (list && /^\s{2,}\S/.test(line)) {
      list.items[list.items.length - 1] += " " + line.trim();
      continue;
    }
    flushList();
    para.push(line);
  }
  flushPara();
  flushList();
  return blocks;
}

const INLINE = /(`[^`]+`|\*\*[^*]+\*\*)/g;

export function InlineText({ text }: { text: string }) {
  const parts = text.split(INLINE);
  return (
    <>
      {parts.map((part, i) => {
        if (part.startsWith("`") && part.endsWith("`") && part.length > 2)
          return (
            <code key={i} className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]">
              {part.slice(1, -1)}
            </code>
          );
        if (part.startsWith("**") && part.endsWith("**") && part.length > 4)
          return <strong key={i}>{part.slice(2, -2)}</strong>;
        return <Fragment key={i}>{part}</Fragment>;
      })}
    </>
  );
}

export function MiniMarkdown({
  source,
  className,
  renderInline = (t) => <InlineText text={t} />,
  renderAfterCode,
}: {
  source: string;
  className?: string;
  renderInline?: (text: string) => ReactNode;
  /** Called with a code block's text, to render anything that must follow it (e.g. chips). */
  renderAfterCode?: (code: string) => ReactNode;
}) {
  const blocks = parseBlocks(source);
  return (
    <div className={cn("space-y-3 text-sm leading-relaxed", className)}>
      {blocks.map((b, i) => {
        if (b.kind === "code")
          return (
            <div key={i}>
              <pre className="overflow-x-auto rounded-lg border bg-muted/50 p-3 font-mono text-[0.8rem] leading-relaxed">
                <code>{b.text.replace(/\u0000\d+\u0000/g, "")}</code>
              </pre>
              {renderAfterCode?.(b.text)}
            </div>
          );
        if (b.kind === "heading")
          return (
            <p key={i} className="font-semibold">
              {renderInline(b.text)}
            </p>
          );
        if (b.kind === "list") {
          const Tag = b.ordered ? "ol" : "ul";
          return (
            <Tag key={i} className={cn("space-y-1 pl-5", b.ordered ? "list-decimal" : "list-disc")}>
              {b.items.map((item, j) => (
                <li key={j}>{renderInline(item)}</li>
              ))}
            </Tag>
          );
        }
        // Markdown semantics: a single newline inside a paragraph is a space (source docs
        // are hard-wrapped at ~80 columns).
        return <p key={i}>{renderInline(b.text.replace(/[ \t]*\n[ \t]*/g, " "))}</p>;
      })}
    </div>
  );
}
