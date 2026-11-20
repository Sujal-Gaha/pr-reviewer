import React from "react";
import { NavLink } from "react-router";

export interface LayoutProps {
  children: React.ReactNode;
}

export function Layout({ children }: LayoutProps) {
  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col font-sans">
      {/* WCAG 2.4.1 Skip Link */}
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-4 focus:left-4 focus:z-50 focus:px-4 focus:py-2 focus:bg-emerald-600 focus:text-white focus:rounded-lg focus:shadow-lg focus:outline-none focus:ring-2 focus:ring-white"
      >
        Skip to content
      </a>

      <header className="border-b border-slate-800 bg-slate-900/60 backdrop-blur px-6 py-4 flex items-center justify-between sticky top-0 z-40">
        <div className="flex items-center gap-3">
          <div
            aria-hidden="true"
            className="h-8 w-8 rounded-lg bg-emerald-500/20 text-emerald-400 flex items-center justify-center font-bold text-lg border border-emerald-500/30 select-none shadow-sm shadow-emerald-500/10"
          >
            PR
          </div>
          <div>
            <h1 className="text-base font-semibold leading-none tracking-tight text-white">
              AI Pull Request Reviewer
            </h1>
            <p className="text-xs text-slate-400 mt-1">
              Parallel specialist review engine with human approval barrier
            </p>
          </div>
        </div>

        <nav
          aria-label="Main Navigation"
          className="flex items-center gap-1.5 bg-slate-900 border border-slate-800 p-1 rounded-xl"
        >
          <NavLink
            to="/"
            end
            className={({ isActive }) =>
              `px-3.5 py-1.5 text-xs font-medium rounded-lg transition min-h-[32px] flex items-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 ${
                isActive
                  ? "bg-emerald-600 text-white font-semibold shadow-sm"
                  : "text-slate-300 hover:text-white hover:bg-slate-800/80"
              }`
            }
          >
            Reviews
          </NavLink>
          <NavLink
            to="/guidelines"
            className={({ isActive }) =>
              `px-3.5 py-1.5 text-xs font-medium rounded-lg transition min-h-[32px] flex items-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 ${
                isActive
                  ? "bg-emerald-600 text-white font-semibold shadow-sm"
                  : "text-slate-300 hover:text-white hover:bg-slate-800/80"
              }`
            }
          >
            Guidelines
          </NavLink>
        </nav>
      </header>

      <main
        id="main"
        className="flex-1 max-w-6xl w-full mx-auto p-6 flex flex-col"
      >
        {children}
      </main>

      <footer className="border-t border-slate-900 bg-slate-950 py-4 px-6 text-center text-xs text-slate-400">
        AI Pull Request Reviewer · Parallel Specialist Graph with Checkpointed
        Human Gate
      </footer>
    </div>
  );
}
