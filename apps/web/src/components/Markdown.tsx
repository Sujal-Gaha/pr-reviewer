import React from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Badge } from "./ui/Badge";

export interface MarkdownProps {
  content: string;
  className?: string;
}

function safeUrlTransform(url: string): string {
  try {
    const trimmed = url.trim();
    if (trimmed.startsWith("#") || trimmed.startsWith("/")) {
      return trimmed;
    }
    const parsed = new URL(trimmed);
    if (
      parsed.protocol === "http:" ||
      parsed.protocol === "https:" ||
      parsed.protocol === "mailto:"
    ) {
      return trimmed;
    }
  } catch {
    // If not a valid absolute URL, check if it's a relative path
    if (url.startsWith("./") || url.startsWith("../")) {
      return url;
    }
  }
  return "";
}

function renderTextWithRedactedBadge(text: string): React.ReactNode {
  if (!text.includes("[REDACTED_SECRET]")) {
    return text;
  }

  const parts = text.split("[REDACTED_SECRET]");
  return parts.flatMap((part, idx) => {
    if (idx < parts.length - 1) {
      return [
        part,
        <Badge
          key={`redacted-${idx}`}
          variant="critical"
          size="sm"
          className="mx-1 font-mono"
        >
          [REDACTED_SECRET]
        </Badge>,
      ];
    }
    return [part];
  });
}

export function Markdown({ content, className = "" }: MarkdownProps) {
  return (
    <div
      className={`prose prose-invert max-w-none text-sm text-slate-200 leading-relaxed ${className}`}
    >
      <ReactMarkdown
        skipHtml={true}
        remarkPlugins={[remarkGfm]}
        urlTransform={safeUrlTransform}
        components={{
          img: () => null, // Suppress tracking images entirely
          a: ({ href, children }) => (
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              className="text-emerald-400 hover:text-emerald-300 underline font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 rounded"
            >
              {children}
            </a>
          ),
          p: ({ children }) => {
            return (
              <p className="mb-3 last:mb-0">
                {React.Children.map(children, (child) =>
                  typeof child === "string"
                    ? renderTextWithRedactedBadge(child)
                    : child,
                )}
              </p>
            );
          },
          li: ({ children }) => {
            return (
              <li className="my-1">
                {React.Children.map(children, (child) =>
                  typeof child === "string"
                    ? renderTextWithRedactedBadge(child)
                    : child,
                )}
              </li>
            );
          },
          code: ({ className: codeClass, children, ...props }) => {
            const isInline =
              !codeClass &&
              typeof children === "string" &&
              !children.includes("\n");
            if (isInline) {
              return (
                <code
                  className="bg-slate-800 text-emerald-300 px-1.5 py-0.5 rounded text-xs font-mono border border-slate-700/60"
                  {...props}
                >
                  {children}
                </code>
              );
            }
            return (
              <code className="text-xs font-mono leading-relaxed" {...props}>
                {children}
              </code>
            );
          },
          pre: ({ children }) => (
            <pre className="bg-slate-950 border border-slate-800 rounded-xl p-4 my-3 overflow-x-auto text-xs font-mono text-slate-200">
              {children}
            </pre>
          ),
          table: ({ children }) => (
            <div className="overflow-x-auto my-3 border border-slate-800 rounded-lg">
              <table className="w-full text-left text-xs border-collapse">
                {children}
              </table>
            </div>
          ),
          th: ({ children }) => (
            <th className="bg-slate-900 border-b border-slate-800 px-3 py-2 text-slate-300 font-semibold">
              {children}
            </th>
          ),
          td: ({ children }) => (
            <td className="border-b border-slate-800/60 px-3 py-2 text-slate-300">
              {children}
            </td>
          ),
          blockquote: ({ children }) => (
            <blockquote className="border-l-4 border-emerald-500/60 bg-emerald-950/20 px-4 py-2 my-2 rounded-r text-slate-300 italic text-xs">
              {children}
            </blockquote>
          ),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
