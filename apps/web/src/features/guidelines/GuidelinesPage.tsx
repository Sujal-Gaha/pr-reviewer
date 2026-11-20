import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import React, { useState } from "react";
import { api } from "../../api/client";
import type { FindingCategory, GuidelineView } from "../../api/types";
import { Markdown } from "../../components/Markdown";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import {
  Card,
  CardContent,
  CardDescription,
  CardTitle,
} from "../../components/ui/Card";
import { Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Textarea } from "../../components/ui/Textarea";

export function GuidelinesPage() {
  const queryClient = useQueryClient();
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [inspectGuideline, setInspectGuideline] =
    useState<GuidelineView | null>(null);
  const [deleteId, setDeleteId] = useState<string | null>(null);

  // Form state
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState<FindingCategory>("maintainability");
  const [content, setContent] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const {
    data: guidelines,
    isLoading,
    isError,
  } = useQuery({
    queryKey: ["guidelines"],
    queryFn: () => api.listGuidelines(),
  });

  const createMutation = useMutation({
    mutationFn: (payload: {
      title: string;
      category: FindingCategory;
      content: string;
    }) => api.createGuideline(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["guidelines"] });
      setIsAddModalOpen(false);
      setTitle("");
      setContent("");
      setFormError(null);
    },
    onError: (err: unknown) => {
      setFormError(
        err instanceof Error ? err.message : "Failed to ingest guideline",
      );
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => api.deleteGuideline(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["guidelines"] });
      setDeleteId(null);
    },
  });

  function handleFileUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (event) => {
      const text = event.target?.result as string;
      if (text) {
        setContent(text);
        if (!title.trim()) {
          setTitle(file.name.replace(/\.(md|txt)$/, "").replace(/[-_]/g, " "));
        }
      }
    };
    reader.readAsText(file);
  }

  function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim() || !content.trim()) {
      setFormError("Title and markdown content are required.");
      return;
    }

    createMutation.mutate({
      title: title.trim(),
      category,
      content,
    });
  }

  return (
    <div className="space-y-6 flex-1 flex flex-col">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-white tracking-tight">
            Coding Guidelines
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Manage repository coding standards and style rules embedded into
            ChromaDB for specialist guidance.
          </p>
        </div>

        <Button variant="primary" onClick={() => setIsAddModalOpen(true)}>
          <svg
            className="w-4 h-4 mr-1.5"
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
            strokeWidth={2}
            aria-hidden="true"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M12 4v16m8-8H4"
            />
          </svg>
          Add Guideline
        </Button>
      </div>

      {isLoading ? (
        <div className="space-y-3 animate-pulse">
          {[1, 2, 3].map((i) => (
            <div
              key={i}
              className="h-20 bg-slate-900/60 border border-slate-800 rounded-xl"
            />
          ))}
        </div>
      ) : isError ? (
        <Card>
          <CardContent className="text-center py-8">
            <p className="text-sm text-rose-300">
              Failed to load guidelines from server.
            </p>
          </CardContent>
        </Card>
      ) : !guidelines || guidelines.length === 0 ? (
        <Card className="flex-1 flex flex-col items-center justify-center py-16 text-center border-dashed">
          <div className="h-12 w-12 rounded-full bg-slate-800/80 flex items-center justify-center text-slate-400 mb-3 border border-slate-700">
            <svg
              className="w-6 h-6"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth={1.5}
              aria-hidden="true"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M12 6.253v13m0-13C10.832 5.477 9.246 5 7.5 5S4.168 5.477 3 6.253v13C4.168 18.477 5.754 18 7.5 18s3.332.477 4.5 1.253m0-13C13.168 5.477 14.754 5 16.5 5c1.747 0 3.332.477 4.5 1.253v13C19.832 18.477 18.247 18 16.5 18c-1.746 0-3.332.477-4.5 1.253"
              />
            </svg>
          </div>
          <CardTitle className="text-base text-slate-200">
            No Guidelines Registered
          </CardTitle>
          <CardDescription className="max-w-md mt-1 mb-5">
            Add team coding standards or architectural guidelines. They will be
            parsed into rule chunks and indexed for semantic retrieval during
            code reviews.
          </CardDescription>
          <Button variant="primary" onClick={() => setIsAddModalOpen(true)}>
            Upload Guideline
          </Button>
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-3">
          {guidelines.map((g) => {
            const dateStr = g.created_at
              ? new Date(g.created_at).toLocaleDateString(undefined, {
                  dateStyle: "medium",
                })
              : "Indexed";

            return (
              <Card key={g.id} className="hover:border-slate-700 transition">
                <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="space-y-1.5 flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h4 className="text-base font-semibold text-white truncate">
                        {g.title}
                      </h4>
                      <Badge variant={g.category}>{g.category}</Badge>
                      <span className="text-xs font-mono text-emerald-400 bg-emerald-950/80 px-2 py-0.5 rounded border border-emerald-500/40">
                        {g.chunk_count}{" "}
                        {g.chunk_count === 1 ? "Rule Chunk" : "Rule Chunks"}
                      </span>
                    </div>

                    <div className="flex items-center gap-2 text-xs text-slate-400">
                      <span>Indexed: {dateStr}</span>
                      <span>•</span>
                      <span className="font-mono text-slate-400 truncate max-w-sm">
                        ID: {g.id}
                      </span>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 self-end sm:self-center">
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => setInspectGuideline(g)}
                    >
                      Inspect Chunks
                    </Button>
                    <Button
                      variant="destructive"
                      size="sm"
                      onClick={() => setDeleteId(g.id)}
                    >
                      Delete
                    </Button>
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {/* Add Guideline Modal */}
      <Modal
        isOpen={isAddModalOpen}
        onClose={() => setIsAddModalOpen(false)}
        title="Add Coding Guideline"
        description="Ingest markdown standards. Text will be chunked into rules and stored in ChromaDB."
        maxWidth="xl"
        isLoading={createMutation.isPending}
      >
        <form onSubmit={handleCreate} className="space-y-4">
          {formError && (
            <Alert variant="destructive" title="Validation Error">
              {formError}
            </Alert>
          )}

          <Input
            label="Document / Standard Title"
            placeholder="e.g. Clean Architecture & Security Practices"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
          />

          <div>
            <label
              htmlFor="guideline-category"
              className="text-xs font-medium text-slate-300 block mb-1.5"
            >
              Primary Specialty Category
            </label>
            <select
              id="guideline-category"
              value={category}
              onChange={(e) => setCategory(e.target.value as FindingCategory)}
              className="w-full bg-slate-900 border border-slate-700 text-slate-200 text-sm rounded-lg px-3.5 py-2 min-h-[38px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500"
            >
              <option value="maintainability">Maintainability</option>
              <option value="security">Security</option>
              <option value="correctness">Correctness</option>
            </select>
          </div>

          <div>
            <div className="flex items-center justify-end mb-1">
              <label className="text-xs text-emerald-400 hover:text-emerald-300 cursor-pointer font-medium focus-within:ring-2 focus-within:ring-emerald-500 rounded px-1">
                Upload .md file
                <input
                  type="file"
                  accept=".md,.txt,text/markdown"
                  className="sr-only"
                  onChange={handleFileUpload}
                />
              </label>
            </div>
            <Textarea
              id="guideline-content"
              label="Markdown Rules Content"
              rows={8}
              value={content}
              onChange={(e) => setContent(e.target.value)}
              placeholder="## Rule: Parameterized SQL Queries&#10;Never concatenate variables into raw SQL strings. Always use parameterized queries."
              required
            />
          </div>

          <div className="pt-2 flex justify-end gap-3">
            <Button
              variant="outline"
              onClick={() => setIsAddModalOpen(false)}
              disabled={createMutation.isPending}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              isLoading={createMutation.isPending}
            >
              Ingest & Index
            </Button>
          </div>
        </form>
      </Modal>

      {/* Inspect Guideline Chunks Modal */}
      {inspectGuideline && (
        <Modal
          isOpen={true}
          onClose={() => setInspectGuideline(null)}
          title={inspectGuideline.title}
          description={`Category: ${inspectGuideline.category} · ${inspectGuideline.chunk_count} rule chunk(s)`}
          maxWidth="2xl"
        >
          <div className="space-y-4">
            <div className="bg-slate-950 p-4 rounded-xl border border-slate-800">
              <Markdown content={inspectGuideline.content} />
            </div>

            <div className="flex justify-end">
              <Button
                variant="secondary"
                onClick={() => setInspectGuideline(null)}
              >
                Close
              </Button>
            </div>
          </div>
        </Modal>
      )}

      {/* Confirm Delete Modal */}
      {deleteId && (
        <Modal
          isOpen={true}
          onClose={() => setDeleteId(null)}
          title="Delete Coding Standard"
          description="Are you sure you want to remove this guideline? It will be deleted from ChromaDB and SQLite."
          maxWidth="sm"
          isLoading={deleteMutation.isPending}
        >
          <div className="flex justify-end gap-3 pt-3">
            <Button
              variant="outline"
              onClick={() => setDeleteId(null)}
              disabled={deleteMutation.isPending}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              onClick={() => deleteMutation.mutate(deleteId)}
              isLoading={deleteMutation.isPending}
            >
              Confirm Delete
            </Button>
          </div>
        </Modal>
      )}
    </div>
  );
}
