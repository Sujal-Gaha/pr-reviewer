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
    if (parsed.protocol === "http:" || parsed.protocol === "https:" || parsed.protocol === "mailto:") {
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
        <Badge key={`redacted-${idx}`} variant="critical" size="sm" className="mx-1 font-mono">
          [REDACTED_SECRET]
        </Badge>,
      ];
    }
    return [part];
  });
}

export function Markdown({ content, className = "" }: MarkdownProps) {
  return (
    <div className={`prose max-w-none text-sm text-foreground leading-relaxed ${className}`}>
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
              className="text-primary hover:text-primary/80 underline font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded"
            >
              {children}
            </a>
          ),
          p: ({ children }) => {
            return (
              <p className="mb-3 last:mb-0">
                {React.Children.map(children, (child) =>
                  typeof child === "string" ? renderTextWithRedactedBadge(child) : child
                )}
              </p>
            );
          },
          li: ({ children }) => {
            return (
              <li className="my-1">
                {React.Children.map(children, (child) =>
                  typeof child === "string" ? renderTextWithRedactedBadge(child) : child
                )}
              </li>
            );
          },
          code: ({ className: codeClass, children, ...props }) => {
            const isInline = !codeClass && typeof children === "string" && !children.includes("\n");
            if (isInline) {
              return (
                <code
                  className="bg-secondary text-primary px-1.5 py-0.5 rounded text-xs font-mono border border-border/60"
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
            <pre className="bg-background border border-border rounded-xl p-4 my-3 overflow-x-auto text-xs font-mono text-foreground">
              {children}
            </pre>
          ),
          table: ({ children }) => (
            <div className="overflow-x-auto my-3 border border-border rounded-lg">
              <table className="w-full text-left text-xs border-collapse">{children}</table>
            </div>
          ),
          th: ({ children }) => (
            <th className="bg-card border-b border-border px-3 py-2 text-foreground/80 font-semibold">{children}</th>
          ),
          td: ({ children }) => <td className="border-b border-border/60 px-3 py-2 text-foreground/80">{children}</td>,
          blockquote: ({ children }) => (
            <blockquote className="border-l-4 border-primary/60 bg-primary/5 px-4 py-2 my-2 rounded-r text-foreground/80 italic text-xs">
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
