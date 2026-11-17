import { useState } from 'react'

export function App() {
  const [activeTab, setActiveTab] = useState<'dashboard' | 'guidelines'>('dashboard')

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col font-sans">
      <header className="border-b border-slate-800 bg-slate-900/60 backdrop-blur px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="h-8 w-8 rounded-lg bg-emerald-500/20 text-emerald-400 flex items-center justify-center font-bold text-lg border border-emerald-500/30">
            PR
          </div>
          <div>
            <h1 className="text-base font-semibold leading-none tracking-tight">AI Pull Request Reviewer</h1>
            <p className="text-xs text-slate-400 mt-1">Parallel specialist review engine with human approval gate</p>
          </div>
        </div>
        <nav className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setActiveTab('dashboard')}
            className={`px-3 py-1.5 text-xs font-medium rounded-md transition ${
              activeTab === 'dashboard'
                ? 'bg-emerald-600 text-white'
                : 'text-slate-300 hover:text-white hover:bg-slate-800'
            }`}
          >
            Reviews
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('guidelines')}
            className={`px-3 py-1.5 text-xs font-medium rounded-md transition ${
              activeTab === 'guidelines'
                ? 'bg-emerald-600 text-white'
                : 'text-slate-300 hover:text-white hover:bg-slate-800'
            }`}
          >
            Guidelines
          </button>
        </nav>
      </header>

      <main className="flex-1 p-6 max-w-6xl mx-auto w-full">
        {activeTab === 'dashboard' ? (
          <section className="space-y-6">
            <div className="bg-slate-900/50 border border-slate-800 rounded-xl p-6">
              <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400 mb-2">
                New Review
              </h2>
              <p className="text-sm text-slate-300 mb-4">
                Analyze a local git diff, commit range, or GitHub pull request URL.
              </p>
              <div className="flex gap-3">
                <input
                  type="text"
                  placeholder="e.g. HEAD~1, diff path, or https://github.com/org/repo/pull/1"
                  className="flex-1 bg-slate-900 border border-slate-700 rounded-lg px-3.5 py-2 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
                  readOnly
                  value=""
                />
                <button
                  type="button"
                  className="bg-emerald-600 hover:bg-emerald-500 text-white px-4 py-2 rounded-lg text-sm font-medium transition cursor-not-allowed opacity-75"
                  disabled
                >
                  Start Review
                </button>
              </div>
            </div>

            <div className="bg-slate-900/30 border border-slate-800/80 rounded-xl p-8 text-center">
              <p className="text-sm text-slate-400">No review runs recorded yet.</p>
            </div>
          </section>
        ) : (
          <section className="bg-slate-900/50 border border-slate-800 rounded-xl p-6">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400 mb-2">
              Coding Guidelines
            </h2>
            <p className="text-sm text-slate-300 mb-4">
              Stored in ChromaDB and injected into specialist prompts.
            </p>
            <div className="bg-slate-900/30 border border-slate-800/80 rounded-xl p-8 text-center">
              <p className="text-sm text-slate-400">No guidelines uploaded yet.</p>
            </div>
          </section>
        )}
      </main>
    </div>
  )
}
