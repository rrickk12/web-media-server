import { type ReactNode, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  type Library,
  type LibraryCreatePayload,
  type LibraryPath,
  triggerScan,
  fetchLibraries,
  createLibrary,
  updateLibrary,
  deleteLibrary,
  getJob,
  resetDatabase,
  type Job,
  type ScanRequestBody,
} from "./lib/api";
import { GallerySection } from "./components/gallery/GallerySection";

function cn(...classes: Array<string | false | null | undefined>) {
  return classes.filter(Boolean).join(" ");
}

function SectionContainer({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-neutral-800 bg-neutral-900/60 p-6">
      <h2 className="text-xl font-semibold text-neutral-100">{title}</h2>
      <div className="mt-4 space-y-4">{children}</div>
    </section>
  );
}

function CreateLibraryForm() {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<LibraryCreatePayload>({
    name: "",
    root_path: "",
    include_patterns: "*.jpg;*.png;*.mp4",
    exclude_patterns: "",
    recursive: true,
    paths: [],
  });

  const mutation = useMutation({
    mutationFn: createLibrary,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["libraries"] });
      setForm({
        name: "",
        root_path: "",
        include_patterns: "*.jpg;*.png;*.mp4",
        exclude_patterns: "",
        recursive: true,
        paths: [],
      });
    },
  });

  const canSubmit = form.name.trim().length > 0;

  return (
    <SectionContainer title="Add Library">
      <form
        className="grid grid-cols-1 gap-4 md:grid-cols-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (!canSubmit) return;
          mutation.mutate({
            ...form,
            root_path: form.root_path || null,
            include_patterns: form.include_patterns || null,
            exclude_patterns: form.exclude_patterns || null,
            paths:
              form.paths && form.paths.length > 0
                ? form.paths
                : form.root_path
                ? [{ path: form.root_path, recursive: form.recursive ?? true }]
                : [],
          });
        }}
      >
        <label className="flex flex-col text-sm text-neutral-300">
          Name
          <input
            className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-neutral-100 focus:border-neutral-500 focus:outline-none"
            value={form.name}
            onChange={(event) => setForm((prev) => ({ ...prev, name: event.target.value }))}
            placeholder="My Library"
          />
        </label>
        <label className="flex flex-col text-sm text-neutral-300">
          Root Path
          <input
            className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-neutral-100 focus:border-neutral-500 focus:outline-none"
            value={form.root_path ?? ""}
            onChange={(event) => setForm((prev) => ({ ...prev, root_path: event.target.value }))}
            placeholder="D:/Media"
          />
        </label>
        <label className="flex flex-col text-sm text-neutral-300">
          Include Patterns
          <input
            className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-neutral-100 focus:border-neutral-500 focus:outline-none"
            value={form.include_patterns ?? ""}
            onChange={(event) =>
              setForm((prev) => ({ ...prev, include_patterns: event.target.value }))
            }
            placeholder="*.jpg;*.png;*.mp4"
          />
        </label>
        <label className="flex flex-col text-sm text-neutral-300">
          Exclude Patterns
          <input
            className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-neutral-100 focus:border-neutral-500 focus:outline-none"
            value={form.exclude_patterns ?? ""}
            onChange={(event) =>
              setForm((prev) => ({ ...prev, exclude_patterns: event.target.value }))
            }
            placeholder="*.tmp"
          />
        </label>
        <label className="flex items-center gap-2 text-sm text-neutral-300 md:col-span-2">
          <input
            type="checkbox"
            checked={form.recursive ?? true}
            onChange={(event) => setForm((prev) => ({ ...prev, recursive: event.target.checked }))}
          />
          Recursive scan by default
        </label>
        <div className="md:col-span-2">
          <button
            type="submit"
            className={cn(
              "rounded bg-emerald-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-emerald-500",
              !canSubmit && "cursor-not-allowed opacity-60",
            )}
            disabled={!canSubmit || mutation.isLoading}
          >
            {mutation.isLoading ? "Creating..." : "Create Library"}
          </button>
        </div>
        {mutation.isError && (
          <p className="md:col-span-2 text-sm text-red-400">Failed to create library.</p>
        )}
      </form>
    </SectionContainer>
  );
}

interface LibraryCardProps {
  library: Library;
  onScan: (job: Job) => void;
}

function LibraryCard({ library, onScan }: LibraryCardProps) {
  const queryClient = useQueryClient();
  const [paths, setPaths] = useState<Array<LibraryPath>>([]);
  const [newPath, setNewPath] = useState<string>("");
  const [newRecursive, setNewRecursive] = useState<boolean>(true);

  useEffect(() => {
    setPaths(library.paths);
  }, [library]);

  const pathsPayload = useMemo(
    () => paths.map((path) => ({ path: path.path, recursive: path.recursive })),
    [paths],
  );

  const hasChanges = useMemo(() => {
    if (library.paths.length !== paths.length) {
      return true;
    }
    return paths.some((entry, index) => {
      const original = library.paths[index];
      return !original || original.path !== entry.path || original.recursive !== entry.recursive;
    });
  }, [library.paths, paths]);

  const updateMutation = useMutation({
    mutationFn: (payload: { paths: Array<{ path: string; recursive: boolean }> }) =>
      updateLibrary(library.id, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["libraries"] });
    },
  });

  const scanMutation = useMutation({
    mutationFn: (body: ScanRequestBody) => triggerScan(library.id, body),
    onSuccess: (job) => {
      onScan(job);
      queryClient.invalidateQueries({ queryKey: ["libraries"] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteLibrary(library.id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["libraries"] });
    },
  });

  const handleAddPath = () => {
    if (!newPath.trim()) return;
    setPaths((previous) => [
      ...previous,
      { id: Date.now(), path: newPath.trim(), recursive: newRecursive },
    ]);
    setNewPath("");
    setNewRecursive(true);
  };

  return (
    <div className="rounded-lg border border-neutral-800 bg-neutral-950/70 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold text-neutral-100">{library.name}</h3>
          <p className="text-sm text-neutral-400">Root: {library.root_path ?? "—"}</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() =>
              scanMutation.mutate({ paths: library.paths.map((p) => ({ path: p.path, recursive: p.recursive })) })
            }
            className="rounded bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-500"
            disabled={scanMutation.isLoading}
          >
            {scanMutation.isLoading ? "Scanning..." : "Scan"}
          </button>
          <button
            onClick={() => deleteMutation.mutate()}
            className="rounded bg-red-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-500"
            disabled={deleteMutation.isLoading}
          >
            Delete
          </button>
        </div>
        {scanMutation.isError && <p className="text-xs text-red-400">Failed to start scan.</p>}
        {deleteMutation.isError && <p className="text-xs text-red-400">Failed to delete library.</p>}
      </div>

      <div className="mt-4 space-y-3 text-sm text-neutral-200">
        <div>
          <span className="font-medium text-neutral-300">Include:</span> {library.include_patterns ?? "—"}
        </div>
        <div>
          <span className="font-medium text-neutral-300">Exclude:</span> {library.exclude_patterns ?? "—"}
        </div>
      </div>

      <div className="mt-4 space-y-3">
        <div className="flex items-center gap-2">
          <input
            className="flex-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-100 focus:border-neutral-500 focus:outline-none"
            value={newPath}
            onChange={(event) => setNewPath(event.target.value)}
            placeholder="D:/Media/Photos"
          />
          <label className="flex items-center gap-2 text-xs text-neutral-300">
            <input
              type="checkbox"
              checked={newRecursive}
              onChange={(event) => setNewRecursive(event.target.checked)}
            />
            Recursive
          </label>
          <button
            onClick={handleAddPath}
            className="rounded bg-neutral-200 px-3 py-1.5 text-xs font-medium text-neutral-900 hover:bg-white"
          >
            Add Path
          </button>
        </div>

        <ul className="space-y-2">
          {paths.map((pathEntry, index) => (
            <li
              key={`${pathEntry.id ?? pathEntry.path}-${index}`}
              className="flex items-center justify-between rounded border border-neutral-800 bg-neutral-900/60 px-3 py-2 text-sm text-neutral-200"
            >
              <div>
                <div className="font-medium text-neutral-100">{pathEntry.path}</div>
                <div className="text-xs text-neutral-400">
                  {pathEntry.recursive ? "Recursive" : "Shallow"}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <label className="flex items-center gap-1 text-xs text-neutral-300">
                  <input
                    type="checkbox"
                    checked={pathEntry.recursive}
                    onChange={(event) =>
                      setPaths((prev) =>
                        prev.map((entry, idx) =>
                          idx === index ? { ...entry, recursive: event.target.checked } : entry,
                        ),
                      )
                    }
                  />
                  Recursive
                </label>
                <button
                  onClick={() => setPaths((prev) => prev.filter((_, idx) => idx !== index))}
                  className="rounded bg-neutral-800 px-2 py-1 text-xs text-neutral-300 hover:bg-neutral-700"
                >
                  Remove
                </button>
              </div>
            </li>
          ))}
          {paths.length === 0 && (
            <li className="text-sm text-neutral-400">No paths configured.</li>
          )}
        </ul>

        <button
          onClick={() => updateMutation.mutate({ paths: pathsPayload })}
          className={cn(
            "rounded bg-neutral-200 px-4 py-2 text-sm font-medium text-neutral-900 hover:bg-white",
            (!hasChanges || updateMutation.isLoading) && "cursor-not-allowed opacity-60",
          )}
          disabled={!hasChanges || updateMutation.isLoading}
        >
          {updateMutation.isLoading ? "Saving..." : "Save Paths"}
        </button>
        {updateMutation.isError && (
          <p className="text-sm text-red-400">Failed to update paths.</p>
        )}
      </div>
    </div>
  );
}

interface ScanJobProgressProps {
  jobId: number;
  onComplete: (job: Job) => void;
}

function ScanJobProgress({ jobId, onComplete }: ScanJobProgressProps) {
  const { data: job } = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => getJob(jobId),
    refetchInterval: (jobData) =>
      jobData && (jobData.status === "completed" || jobData.status === "failed") ? false : 1500,
  });

  useEffect(() => {
    if (!job) return;
    if (job.status === "completed" || job.status === "failed") {
      onComplete(job);
    }
  }, [job, onComplete]);

  if (!job) {
    return null;
  }

  const { progress, total, status } = job;
  const percentage = total > 0 ? Math.round((progress / total) * 100) : 0;

  return (
    <div className="rounded border border-neutral-800 bg-neutral-950/60 px-4 py-3 text-sm text-neutral-200">
      <div className="flex items-center justify-between">
        <div>
          <p className="font-medium text-neutral-100">Job #{job.id}</p>
          <p className="text-xs text-neutral-400">Status: {status}</p>
        </div>
        <div className="text-xs text-neutral-400">
          {total > 0 ? `${progress}/${total} (${percentage}%)` : "Preparing..."}
        </div>
      </div>
      {job.error && <p className="mt-2 text-xs text-red-400">{job.error}</p>}
      {job.result?.summary && (
        <div className="mt-2 grid grid-cols-3 gap-2 text-xs text-neutral-300">
          <div>Created: {job.result.summary.created}</div>
          <div>Updated: {job.result.summary.updated}</div>
          <div>Tagged: {job.result.summary.tagged}</div>
        </div>
      )}
    </div>
  );
}

function App() {
  const queryClient = useQueryClient();
  const { data: libraries = [], isLoading, isError } = useQuery({
    queryKey: ["libraries"],
    queryFn: fetchLibraries,
  });

  const [activeJobIds, setActiveJobIds] = useState<number[]>([]);
  const [recentJobs, setRecentJobs] = useState<Job[]>([]);
  const resetMutation = useMutation({
    mutationFn: resetDatabase,
    onSuccess: () => {
      setActiveJobIds([]);
      setRecentJobs([]);
      queryClient.invalidateQueries({ queryKey: ["libraries"] });
      queryClient.invalidateQueries({ queryKey: ["media"] });
    },
  });

  const handleJobCreated = (job: Job) => {
    setActiveJobIds((ids) => (ids.includes(job.id) ? ids : [...ids, job.id]));
  };

  const handleJobComplete = (job: Job) => {
    setActiveJobIds((ids) => ids.filter((id) => id !== job.id));
    setRecentJobs((jobs) => [job, ...jobs].slice(0, 5));
    queryClient.invalidateQueries({ queryKey: ["libraries"] });
    queryClient.invalidateQueries({ queryKey: ["media"] });
  };

  return (
    <div className="min-h-screen bg-neutral-950 text-neutral-100">
      <main className="mx-auto flex max-w-5xl flex-col gap-8 px-6 py-10">
        <header className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-2">
            <h1 className="text-3xl font-semibold tracking-tight">Web Media Server</h1>
            <p className="text-neutral-400">
              Manage media libraries, tweak scan paths, and trigger background scans with progress
              feedback.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              if (!window.confirm("This will delete all media, libraries, and jobs. Continue?")) {
                return;
              }
              resetMutation.mutate();
            }}
            className={cn(
              "w-full rounded border border-red-700 bg-red-900/50 px-4 py-2 text-sm font-medium text-red-100 transition hover:border-red-500 hover:bg-red-800/60 sm:w-auto",
              resetMutation.isLoading && "cursor-not-allowed opacity-60",
            )}
            disabled={resetMutation.isLoading}
          >
            {resetMutation.isLoading ? "Wiping..." : "Wipe Database"}
          </button>
        </header>
        {resetMutation.isError && (
          <p className="text-sm text-red-400">
            {resetMutation.error instanceof Error
              ? resetMutation.error.message
              : "Failed to reset database."}
          </p>
        )}
        {resetMutation.isSuccess && !resetMutation.isLoading && (
          <p className="text-sm text-emerald-400">Database wiped successfully.</p>
        )}

        <CreateLibraryForm />

        <section className="space-y-4">
          <h2 className="text-xl font-semibold text-neutral-100">Libraries</h2>
          {isLoading && <p className="text-neutral-400">Loading libraries...</p>}
          {isError && <p className="text-red-400">Failed to load libraries.</p>}
          {!isLoading && libraries.length === 0 && (
            <p className="rounded border border-neutral-800 bg-neutral-900/60 px-4 py-3 text-sm text-neutral-400">
              No libraries yet. Create one above to get started.
            </p>
          )}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {libraries.map((library) => (
              <LibraryCard key={library.id} library={library} onScan={handleJobCreated} />
            ))}
          </div>
        </section>

        <SectionContainer title="Gallery">
          <GallerySection libraries={libraries} />
        </SectionContainer>

        {activeJobIds.length > 0 && (
          <SectionContainer title="Active Jobs">
            {activeJobIds.map((jobId) => (
              <ScanJobProgress key={jobId} jobId={jobId} onComplete={handleJobComplete} />
            ))}
          </SectionContainer>
        )}

        {recentJobs.length > 0 && (
          <SectionContainer title="Recent Jobs">
            {recentJobs.map((job) => (
              <div
                key={job.id}
                className="rounded border border-neutral-800 bg-neutral-950/60 px-4 py-3 text-sm text-neutral-200"
              >
                <div className="flex items-center justify-between">
                  <div>
                    <p className="font-medium text-neutral-100">Job #{job.id}</p>
                    <p className="text-xs text-neutral-400">Status: {job.status}</p>
                  </div>
                  {job.result?.summary && (
                    <div className="text-xs text-neutral-400">
                      +{job.result.summary.created} / U:{job.result.summary.updated} /
                      T:{job.result.summary.tagged}
                    </div>
                  )}
                </div>
                {job.error && <p className="mt-2 text-xs text-red-400">{job.error}</p>}
              </div>
            ))}
          </SectionContainer>
        )}
      </main>
    </div>
  );
}

export default App;
















