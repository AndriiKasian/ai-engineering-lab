import { memo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";

/**
 * Safe Markdown for an assistant's answer (Task 3.9.4; Architecture §6.5,
 * Security §5). The answer is untrusted model output, so:
 *
 * - raw HTML is never executed or parsed: the renderer has no HTML plugin, and
 *   markup in the text is shown as text;
 * - only the elements below are rendered (headings, paragraphs, lists, emphasis,
 *   inline code, code blocks, links, line breaks); any other construct (tables,
 *   block quotes, rules, strikethrough) is shown as its plain content, because
 *   no Markdown plugin is installed;
 * - a link must be an absolute `http`, `https` or `mailto` URL; anything else
 *   (`javascript:`, `data:`, relative and malformed URLs) loses its destination
 *   and is shown as text; links open in a new tab without opener access;
 * - an image is never loaded: only its alternative text is shown;
 * - headings are rendered at level 3 and below so that the page keeps its single
 *   `h1` and the section headings above the conversation.
 *
 * Streaming: each update re-renders the text received so far; an unfinished
 * construct (an open code fence, an unclosed emphasis) is rendered as far as it
 * parses, and the text is replaced by the saved answer when the run ends.
 */

const ALLOWED_ELEMENTS = [
  "h1",
  "h2",
  "h3",
  "h4",
  "h5",
  "h6",
  "p",
  "ul",
  "ol",
  "li",
  "em",
  "strong",
  "code",
  "pre",
  "a",
  "br",
  "img",
];

const SAFE_PROTOCOLS = new Set(["http:", "https:", "mailto:"]);

/** The URL if it is absolute with a safe protocol; otherwise nothing. */
function safeUrl(url: string): string | null {
  try {
    return SAFE_PROTOCOLS.has(new URL(url).protocol) ? url : null;
  } catch {
    return null;
  }
}

function heading(tag: "h3" | "h4" | "h5" | "h6") {
  const Tag = tag;
  return function Heading({ children }: { children?: React.ReactNode }) {
    return (
      <Tag className="mt-4 mb-1 text-sm font-semibold first:mt-0">
        {children}
      </Tag>
    );
  };
}

const components: Components = {
  h1: heading("h3"),
  h2: heading("h3"),
  h3: heading("h4"),
  h4: heading("h5"),
  h5: heading("h6"),
  h6: heading("h6"),
  p: ({ children }) => <p className="mt-3 first:mt-0">{children}</p>,
  ul: ({ children }) => (
    <ul className="mt-3 list-disc space-y-1 pl-5 first:mt-0">{children}</ul>
  ),
  ol: ({ children }) => (
    <ol className="mt-3 list-decimal space-y-1 pl-5 first:mt-0">{children}</ol>
  ),
  em: ({ children }) => <em className="italic">{children}</em>,
  strong: ({ children }) => (
    <strong className="font-semibold">{children}</strong>
  ),
  code: ({ children }) => (
    <code className="rounded bg-surface-elevated px-1 py-0.5 font-mono text-[0.85em]">
      {children}
    </code>
  ),
  pre: ({ children }) => (
    <pre className="mt-3 overflow-x-auto rounded-lg bg-surface-elevated p-3 font-mono text-xs leading-relaxed whitespace-pre first:mt-0 [&_code]:bg-transparent [&_code]:p-0">
      {children}
    </pre>
  ),
  a: ({ href, children }) =>
    href === undefined ? (
      <span>{children}</span>
    ) : (
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer nofollow"
        className="text-primary-text underline underline-offset-2"
      >
        {children}
      </a>
    ),
  // Never a request: the source is dropped and the description is shown.
  img: ({ alt }) =>
    alt === undefined || alt === "" ? null : (
      <span className="text-muted-foreground">[image: {alt}]</span>
    ),
};

/** An assistant's answer as safe Markdown. */
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  return (
    <div className="min-w-0 text-sm leading-relaxed break-words">
      <ReactMarkdown
        allowedElements={ALLOWED_ELEMENTS}
        unwrapDisallowed
        urlTransform={safeUrl}
        components={components}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
});
