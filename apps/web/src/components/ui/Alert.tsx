import React from "react";

export interface AlertProps extends React.HTMLAttributes<HTMLDivElement> {
  variant?: "info" | "success" | "warning" | "destructive";
  title?: string;
}

export function Alert({ variant = "info", title, className = "", children, ...props }: AlertProps) {
  const variantStyles = {
    info: "bg-sky-50 dark:bg-sky-950/50 border-sky-500/40 text-sky-800 dark:text-sky-200",
    success: "bg-emerald-50 dark:bg-emerald-950/50 border-emerald-500/40 text-emerald-800 dark:text-emerald-200",
    warning: "bg-amber-50 dark:bg-amber-950/50 border-amber-500/40 text-amber-800 dark:text-amber-200",
    destructive: "bg-rose-50 dark:bg-rose-950/50 border-rose-500/40 text-rose-800 dark:text-rose-200",
  }[variant];

  return (
    <div
      role="alert"
      className={`border rounded-lg p-4 text-sm flex flex-col gap-1 ${variantStyles} ${className}`}
      {...props}
    >
      {title && <h4 className="font-semibold text-sm leading-tight text-foreground">{title}</h4>}
      <div className="leading-relaxed">{children}</div>
    </div>
  );
}
