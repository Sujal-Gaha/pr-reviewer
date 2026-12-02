import React from "react";
import { NavLink } from "react-router";
import { ThemeToggle } from "./ThemeToggle";

export interface LayoutProps {
  children: React.ReactNode;
}

export function Layout({ children }: LayoutProps) {
  return (
    <div className="min-h-screen bg-background text-foreground flex flex-col font-sans">
      {/* WCAG 2.4.1 Skip Link */}
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-4 focus:left-4 focus:z-50 focus:px-4 focus:py-2 focus:bg-primary focus:text-primary-foreground focus:rounded-lg focus:shadow-lg focus:outline-none focus:ring-2 focus:ring-ring"
      >
        Skip to content
      </a>

      <header className="border-b border-border bg-card/60 backdrop-blur px-6 py-4 flex items-center justify-between sticky top-0 z-40">
        <div className="flex items-center gap-3">
          <div
            aria-hidden="true"
            className="h-8 w-8 rounded-lg bg-primary/15 text-primary flex items-center justify-center font-bold text-lg border border-primary/30 select-none shadow-sm shadow-primary/10"
          >
            PR
          </div>
          <div>
            <h1 className="text-base font-semibold leading-none tracking-tight text-foreground">
              AI Pull Request Reviewer
            </h1>
            <p className="text-xs text-muted-foreground mt-1">
              Parallel specialist review engine with human approval barrier
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <nav
            aria-label="Main Navigation"
            className="flex items-center gap-1.5 bg-card border border-border p-1 rounded-xl"
          >
            <NavLink
              to="/"
              end
              className={({ isActive }) =>
                `px-3.5 py-1.5 text-xs font-medium rounded-lg transition min-h-[32px] flex items-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                  isActive
                    ? "bg-primary text-primary-foreground font-semibold shadow-sm"
                    : "text-foreground/80 hover:text-foreground hover:bg-accent"
                }`
              }
            >
              Reviews
            </NavLink>
            <NavLink
              to="/guidelines"
              className={({ isActive }) =>
                `px-3.5 py-1.5 text-xs font-medium rounded-lg transition min-h-[32px] flex items-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                  isActive
                    ? "bg-primary text-primary-foreground font-semibold shadow-sm"
                    : "text-foreground/80 hover:text-foreground hover:bg-accent"
                }`
              }
            >
              Guidelines
            </NavLink>
          </nav>
          <ThemeToggle />
        </div>
      </header>

      <main id="main" className="flex-1 max-w-6xl w-full mx-auto p-6 flex flex-col">
        {children}
      </main>

      <footer className="border-t border-border bg-background py-4 px-6 text-center text-xs text-muted-foreground">
        AI Pull Request Reviewer · Parallel Specialist Graph with Checkpointed Human Gate
      </footer>
    </div>
  );
}
