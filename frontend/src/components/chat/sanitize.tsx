import type { ReactNode } from "react";

const JWT_PATTERN = /eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}/g;
const CONF_PATTERN = /\bconf_[A-Za-z0-9_-]{6,}/g;
const BEARER_PATTERN = /\bBearer\s+[A-Za-z0-9._-]{16,}/gi;

/** Defense-in-depth display scrubber ensuring secrets never render in chat DOM. */
export function scrubDisplaySecrets(text: string): string {
  return text
    .replace(JWT_PATTERN, "[REDACTED_TOKEN]")
    .replace(CONF_PATTERN, "[REDACTED_CONFIRMATION_ID]")
    .replace(BEARER_PATTERN, "Bearer [REDACTED_TOKEN]");
}

function renderInlineFormatting(line: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const tokenRegex = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let idx = 0;

  while ((match = tokenRegex.exec(line)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(line.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(
        <strong key={`${keyPrefix}-b-${idx}`} className="font-semibold">
          {token.slice(2, -2)}
        </strong>,
      );
    } else if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={`${keyPrefix}-c-${idx}`}
          className="rounded bg-stone-200/70 px-1 py-0.5 font-mono text-[11px]"
        >
          {token.slice(1, -1)}
        </code>,
      );
    } else {
      nodes.push(token);
    }
    lastIndex = match.index + token.length;
    idx += 1;
  }

  if (lastIndex < line.length) {
    nodes.push(line.slice(lastIndex));
  }
  return nodes;
}

/**
 * Minimal safe Markdown renderer returning pure React elements.
 * - Supports paragraphs, line breaks, bullet lists, **bold**, and `inline code`.
 * - NEVER uses dangerouslySetInnerHTML; raw HTML tags render strictly as escaped text.
 */
export function SafeMarkdown({ text }: { text: string }) {
  const cleaned = scrubDisplaySecrets(text);
  const lines = cleaned.split(/\r?\n/);
  const blocks: ReactNode[] = [];
  let listItems: string[] = [];
  let blockIdx = 0;

  const flushList = () => {
    if (listItems.length === 0) return;
    blocks.push(
      <ul key={`ul-${blockIdx}`} className="list-disc space-y-1 pl-5">
        {listItems.map((item, i) => (
          <li key={`li-${blockIdx}-${i}`}>{renderInlineFormatting(item, `li-${blockIdx}-${i}`)}</li>
        ))}
      </ul>,
    );
    listItems = [];
    blockIdx += 1;
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (/^[-*]\s+/.test(trimmed)) {
      listItems.push(trimmed.replace(/^[-*]\s+/, ""));
      continue;
    }
    flushList();
    if (!trimmed) continue;
    blocks.push(
      <p key={`p-${blockIdx}`} className="leading-relaxed whitespace-pre-wrap break-words">
        {renderInlineFormatting(rawLine, `p-${blockIdx}`)}
      </p>,
    );
    blockIdx += 1;
  }
  flushList();

  return <div className="space-y-1.5 text-sm">{blocks}</div>;
}
