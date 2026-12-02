import React from "react";

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?:
    | "critical"
    | "high"
    | "medium"
    | "low"
    | "info"
    | "pending"
    | "analyzing"
    | "awaiting_approval"
    | "completed"
    | "failed"
    | "rejected"
    | "correctness"
    | "security"
    | "maintainability"
    | "neutral";
  size?: "sm" | "md";
}

export function Badge({ variant = "neutral", size = "md", className = "", children, ...props }: BadgeProps) {
  const baseStyles = "inline-flex items-center font-semibold rounded-md border tracking-wide uppercase";

  const sizeStyles = {
    sm: "text-[10px] leading-tight px-1.5 py-0.5 gap-1",
    md: "text-xs leading-none px-2.5 py-1 gap-1.5",
  }[size];

  const variantStyles = {
    // Severities (WCAG AA compliant contrast)
    critical: "bg-rose-50 dark:bg-rose-950/80 text-rose-800 dark:text-rose-300 border-rose-500/40",
    high: "bg-amber-50 dark:bg-amber-950/80 text-amber-800 dark:text-amber-300 border-amber-500/40",
    medium: "bg-yellow-50 dark:bg-yellow-950/80 text-yellow-800 dark:text-yellow-300 border-yellow-500/40",
    low: "bg-sky-50 dark:bg-sky-950/80 text-sky-800 dark:text-sky-300 border-sky-500/40",
    info: "bg-card text-foreground/80 border-border",

    // Review Statuses
    pending: "bg-amber-50 dark:bg-amber-950/60 text-amber-800 dark:text-amber-300 border-amber-600/40",
    analyzing: "bg-sky-50 dark:bg-sky-950/70 text-sky-800 dark:text-sky-300 border-sky-500/40 animate-pulse",
    awaiting_approval: "bg-purple-50 dark:bg-purple-950/70 text-purple-800 dark:text-purple-300 border-purple-500/40",
    completed: "bg-emerald-50 dark:bg-emerald-950/70 text-emerald-800 dark:text-emerald-300 border-emerald-500/40",
    failed: "bg-rose-50 dark:bg-rose-950/80 text-rose-800 dark:text-rose-300 border-rose-500/40",
    rejected: "bg-rose-50 dark:bg-rose-950/80 text-rose-800 dark:text-rose-300 border-rose-500/40",

    // Finding Categories
    correctness: "bg-blue-50 dark:bg-blue-950/80 text-blue-800 dark:text-blue-300 border-blue-500/40",
    security: "bg-rose-50 dark:bg-rose-950/80 text-rose-800 dark:text-rose-300 border-rose-500/40",
    maintainability: "bg-purple-50 dark:bg-purple-950/80 text-purple-800 dark:text-purple-300 border-purple-500/40",

    neutral: "bg-secondary text-foreground/80 border-border",
  }[variant];

  return (
    <span className={`${baseStyles} ${sizeStyles} ${variantStyles} ${className}`} {...props}>
      {children}
    </span>
  );
}
