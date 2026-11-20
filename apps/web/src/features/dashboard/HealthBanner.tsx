import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { Badge } from "../../components/ui/Badge";

export function HealthBanner() {
  const {
    data: health,
    isLoading,
    isError,
  } = useQuery({
    queryKey: ["health"],
    queryFn: () => api.getHealth(),
    refetchInterval: 30000,
  });

  if (isLoading) {
    return (
      <div className="bg-slate-900/40 border border-slate-800 rounded-xl px-4 py-3 flex items-center justify-between text-xs text-slate-400 animate-pulse">
        <span>Checking system health...</span>
      </div>
    );
  }

  if (isError || !health) {
    return (
      <div className="bg-rose-950/40 border border-rose-500/40 rounded-xl px-4 py-3 flex items-center justify-between text-xs text-rose-300">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-rose-500 animate-ping" />
          <span>API backend offline or unreachable</span>
        </div>
        <Badge variant="critical" size="sm">
          Disconnected
        </Badge>
      </div>
    );
  }

  const isHealthy = health.status === "ok" && health.database === "connected";

  return (
    <div className="bg-slate-900/60 border border-slate-800/90 rounded-xl px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs shadow-sm">
      <div className="flex items-center gap-3">
        <div className="flex items-center gap-2">
          <span
            aria-hidden="true"
            className={`h-2.5 w-2.5 rounded-full ${
              isHealthy
                ? "bg-emerald-400 shadow-sm shadow-emerald-400/50"
                : "bg-amber-400"
            }`}
          />
          <span className="font-semibold text-slate-200">
            System Status: {health.status.toUpperCase()}
          </span>
        </div>
        <span className="text-slate-600 hidden sm:inline">|</span>
        <span className="text-slate-400 hidden sm:inline">
          Database:{" "}
          <strong className="text-slate-200 font-medium">
            {health.database}
          </strong>
        </span>
      </div>

      <div className="flex items-center gap-3">
        <span className="text-slate-400">
          Model:{" "}
          <strong className="text-slate-200 font-medium">{health.model}</strong>{" "}
          ({health.ollama})
        </span>
        <span className="text-slate-600">|</span>
        <span className="text-slate-400">v{health.version}</span>
      </div>
    </div>
  );
}
