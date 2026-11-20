import React, { useMemo, useState } from "react";
import type { Finding } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { FindingCard } from "./FindingCard";

export interface DiffLine {
  type: "add" | "del" | "context";
  text: string;
  oldLineNumber?: number;
  newLineNumber?: number;
}

export interface DiffHunk {
  header: string;
  lines: DiffLine[];
}

export interface DiffFile {
  filename: string;
  oldPath: string;
  newPath: string;
  hunks: DiffHunk[];
  additions: number;
  deletions: number;
}

export interface DiffViewerProps {
  diffText?: string;
  findings?: Finding[];
  className?: string;
}

/**
 * Robust Unified Diff parser parsing git hunks and line intervals.
 */
export function parseUnifiedDiff(rawDiff: string): DiffFile[] {
  if (!rawDiff || !rawDiff.trim()) return [];

  const files: DiffFile[] = [];
  const lines = rawDiff.split("\n");

  let currentFile: DiffFile | null = null;
  let currentHunk: DiffHunk | null = null;
  let oldLine = 0;
  let newLine = 0;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i] ?? "";

    // File header: diff --git a/... b/...
    if (line.startsWith("diff --git ")) {
      if (currentHunk && currentFile) {
        currentFile.hunks.push(currentHunk);
        currentHunk = null;
      }
      if (currentFile) {
        files.push(currentFile);
      }

      const match = line.match(/^diff --git a\/(.+?) b\/(.+)$/);
      const oldPath = match ? (match[1] ?? "unknown") : "unknown";
      const newPath = match ? (match[2] ?? "unknown") : "unknown";

      currentFile = {
        filename: newPath !== "dev/null" ? newPath : oldPath,
        oldPath,
        newPath,
        hunks: [],
        additions: 0,
        deletions: 0,
      };
      continue;
    }

    // Hunk header: @@ -old_start[,old_count] +new_start[,new_count] @@
    if (line.startsWith("@@ ")) {
      if (currentHunk && currentFile) {
        currentFile.hunks.push(currentHunk);
      }

      const hunkMatch = line.match(
        /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/,
      );
      if (hunkMatch) {
        oldLine = parseInt(hunkMatch[1] ?? "1", 10);
        newLine = parseInt(hunkMatch[2] ?? "1", 10);
      }

      currentHunk = {
        header: line,
        lines: [],
      };
      continue;
    }

    // Process hunk lines
    if (currentHunk) {
      if (line.startsWith("+")) {
        currentHunk.lines.push({
          type: "add",
          text: line.slice(1),
          newLineNumber: newLine++,
        });
        if (currentFile) currentFile.additions++;
      } else if (line.startsWith("-")) {
        currentHunk.lines.push({
          type: "del",
          text: line.slice(1),
          oldLineNumber: oldLine++,
        });
        if (currentFile) currentFile.deletions++;
      } else if (line.startsWith(" ") || line === "") {
        currentHunk.lines.push({
          type: "context",
          text: line.startsWith(" ") ? line.slice(1) : line,
          oldLineNumber: oldLine++,
          newLineNumber: newLine++,
        });
      }
    }
  }

  if (currentHunk && currentFile) {
    currentFile.hunks.push(currentHunk);
  }
  if (currentFile) {
    files.push(currentFile);
  }

  return files;
}

export function DiffViewer({
  diffText = "",
  findings = [],
  className = "",
}: DiffViewerProps) {
  const [collapsedFiles, setCollapsedFiles] = useState<Record<string, boolean>>(
    {},
  );
  const [showAllLines, setShowAllLines] = useState<Record<string, boolean>>({});

  const parsedFiles = useMemo(() => {
    if (diffText.trim()) {
      return parseUnifiedDiff(diffText);
    }

    // If no raw diff was supplied, generate synthesized files from findings snippets
    const fileMap: Record<string, Finding[]> = {};
    for (const f of findings) {
      if (!fileMap[f.file_path]) {
        fileMap[f.file_path] = [];
      }
      fileMap[f.file_path]?.push(f);
    }

    return Object.entries(fileMap).map(([filename, fileFindings]) => {
      const hunks: DiffHunk[] = fileFindings.map((f) => {
        const snippetLines = (f.code_snippet || f.suggestion || f.title).split(
          "\n",
        );
        const start = Math.max(1, f.line_start);
        return {
          header: `@@ -${start},${snippetLines.length} +${start},${snippetLines.length} @@`,
          lines: snippetLines.map((txt, idx) => ({
            type: "add",
            text: txt,
            newLineNumber: start + idx,
          })),
        };
      });

      return {
        filename,
        oldPath: filename,
        newPath: filename,
        hunks,
        additions: hunks.reduce((acc, h) => acc + h.lines.length, 0),
        deletions: 0,
      };
    });
  }, [diffText, findings]);

  function toggleFileCollapse(filename: string) {
    setCollapsedFiles((prev) => ({
      ...prev,
      [filename]: !prev[filename],
    }));
  }

  if (parsedFiles.length === 0) {
    return (
      <div
        className={`p-8 text-center bg-slate-900/40 border border-slate-800 rounded-xl text-slate-400 text-sm ${className}`}
      >
        No diff hunks or file changes to display.
      </div>
    );
  }

  return (
    <div className={`space-y-6 ${className}`}>
      {parsedFiles.map((file) => {
        const isCollapsed = collapsedFiles[file.filename];
        const allHunkLines = file.hunks.flatMap((h) => h.lines);
        const isOverLimit = allHunkLines.length > 500;
        const isExpandedLimit = showAllLines[file.filename];

        // Find findings for this file and track anchored finding IDs to ensure each renders once
        const fileFindings = findings.filter(
          (f) =>
            f.file_path === file.filename ||
            f.file_path.endsWith(file.filename),
        );
        const anchoredFindingIds = new Set<string>();

        return (
          <div
            key={file.filename}
            className="border border-slate-800 rounded-xl overflow-hidden bg-slate-950 shadow-md"
          >
            {/* File Header */}
            <div
              className="p-3.5 bg-slate-900/90 border-b border-slate-800 flex items-center justify-between cursor-pointer select-none"
              onClick={() => toggleFileCollapse(file.filename)}
              role="button"
              tabIndex={0}
              aria-expanded={!isCollapsed}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  toggleFileCollapse(file.filename);
                }
              }}
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <svg
                  className={`w-4 h-4 text-slate-400 transition-transform ${isCollapsed ? "-rotate-90" : ""}`}
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                  strokeWidth={2}
                  aria-hidden="true"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    d="M19 9l-7 7-7-7"
                  />
                </svg>
                <span className="font-mono text-xs font-bold text-slate-100 truncate">
                  {file.filename}
                </span>
                <span className="text-[11px] font-mono text-emerald-400">
                  +{file.additions}
                </span>
                <span className="text-[11px] font-mono text-rose-400">
                  -{file.deletions}
                </span>
              </div>

              <div className="flex items-center gap-2">
                {fileFindings.length > 0 && (
                  <span className="text-xs bg-rose-950/80 text-rose-300 border border-rose-500/40 px-2 py-0.5 rounded-full font-semibold">
                    {fileFindings.length}{" "}
                    {fileFindings.length === 1 ? "Finding" : "Findings"}
                  </span>
                )}
              </div>
            </div>

            {/* Hunk Table */}
            {!isCollapsed && (
              <div className="overflow-x-auto">
                <table className="w-full font-mono text-xs border-collapse">
                  <tbody>
                    {file.hunks.map((hunk, hunkIdx) => {
                      let displayedLines = hunk.lines;
                      if (isOverLimit && !isExpandedLimit) {
                        displayedLines = hunk.lines.slice(0, 500);
                      }

                      return (
                        <React.Fragment key={hunkIdx}>
                          {/* Hunk Scope Header */}
                          <tr className="bg-slate-900/50 text-slate-400 select-none">
                            <td
                              colSpan={3}
                              className="py-1 px-4 text-[11px] text-sky-400/90 font-mono italic border-y border-slate-800/80"
                            >
                              {hunk.header}
                            </td>
                          </tr>

                          {/* Hunk Lines */}
                          {displayedLines.map((line, lineIdx) => {
                            const isAdd = line.type === "add";
                            const isDel = line.type === "del";

                            // DoD #1: Match inline findings directly to the start line coordinate (anchor once)
                            const targetLine =
                              line.newLineNumber ?? line.oldLineNumber;
                            const lineFindings = fileFindings.filter((f) => {
                              const fId =
                                f.id ||
                                `${f.file_path}-${f.line_start}-${f.title}`;
                              if (!targetLine || anchoredFindingIds.has(fId))
                                return false;
                              if (targetLine === f.line_start) {
                                anchoredFindingIds.add(fId);
                                return true;
                              }
                              return false;
                            });

                            return (
                              <React.Fragment key={lineIdx}>
                                <tr
                                  className={`transition-colors hover:bg-slate-800/40 ${
                                    isAdd
                                      ? "bg-emerald-950/30 text-emerald-200"
                                      : isDel
                                        ? "bg-rose-950/30 text-rose-200"
                                        : "text-slate-300"
                                  }`}
                                >
                                  {/* Old Line Number */}
                                  <th
                                    scope="row"
                                    className="w-12 select-none text-right pr-2 py-0.5 text-[11px] text-slate-400 font-normal border-r border-slate-800/60"
                                  >
                                    {line.oldLineNumber ?? ""}
                                  </th>

                                  {/* New Line Number */}
                                  <th
                                    scope="row"
                                    className="w-12 select-none text-right pr-2 py-0.5 text-[11px] text-slate-400 font-normal border-r border-slate-800/60"
                                  >
                                    {line.newLineNumber ?? ""}
                                  </th>

                                  {/* Line Code Text */}
                                  <td className="px-3 py-0.5 whitespace-pre font-mono leading-relaxed select-text">
                                    <span className="inline-block w-4 text-slate-400 select-none">
                                      {isAdd ? "+" : isDel ? "-" : " "}
                                    </span>
                                    {line.text}
                                  </td>
                                </tr>

                                {/* DoD #1: Inline Anchored Findings directly below referenced lines */}
                                {lineFindings.length > 0 && (
                                  <tr>
                                    <td
                                      colSpan={3}
                                      className="p-3 bg-slate-900/90 border-y border-slate-800"
                                    >
                                      <div className="space-y-2">
                                        {lineFindings.map((finding, idx) => (
                                          <FindingCard
                                            key={finding.id || idx}
                                            finding={finding}
                                            isInline={true}
                                          />
                                        ))}
                                      </div>
                                    </td>
                                  </tr>
                                )}
                              </React.Fragment>
                            );
                          })}
                        </React.Fragment>
                      );
                    })}
                  </tbody>
                </table>

                {/* 500-line pagination safeguard */}
                {isOverLimit && !isExpandedLimit && (
                  <div className="p-3 bg-slate-900/60 border-t border-slate-800 text-center">
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() =>
                        setShowAllLines((prev) => ({
                          ...prev,
                          [file.filename]: true,
                        }))
                      }
                    >
                      Show remaining {allHunkLines.length - 500} lines
                    </Button>
                  </div>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
