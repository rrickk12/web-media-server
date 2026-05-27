import { type ReactNode, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  type AdminQueueStatus,
  type Library,
  type LibraryCreatePayload,
  type LibraryPath,
  type ConflictPreviewEntry,
  type ConflictResolution,
  type TagSummary,
  cleanMissing,
  createTag,
  importLibraryFolder,
  migrateLibrary,
  previewImportConflicts,
  previewMigrateConflicts,
  retryFlaggedRedownload,
  triggerScan,
  fetchLibraries,
  fetchQueueStatus,
  fetchTags,
  createLibrary,
  deleteTag,
  updateLibrary,
  updateTag,
  deleteLibrary,
  getJob,
  resetDatabase,
  type Job,
  type ScanRequestBody,
} from "./lib/api";
import {
  DEFAULT_MODAL_SHORTCUTS,
  MODAL_SHORTCUT_ACTIONS,
  MODAL_SHORTCUTS_STORAGE_KEY,
  TAG_SHORTCUTS_STORAGE_KEY,
  type ModalShortcutAction,
  type ModalShortcutBinding,
  type TagShortcutBinding,
  getModalShortcutActionDefinition,
  loadModalShortcuts,
  loadTagShortcuts,
  normaliseShortcutKey,
} from "./lib/shortcuts";
import { GallerySection } from "./components/gallery/GallerySection";

function cn(...classes: Array<string | false | null | undefined>) {
  return classes.filter(Boolean).join(" ");
}

function formatBytes(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let size = value;
  let unitIndex = 0;
  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024;
    unitIndex += 1;
  }
  return `${size.toFixed(size >= 10 || unitIndex === 0 ? 0 : 1)} ${units[unitIndex]}`;
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

type JobSummary = NonNullable<Job["result"]>["summary"];

function buildJobSummary(summary?: JobSummary | null) {
  if (!summary) return [];
  const entries: Array<{ label: string; short: string; value: number | undefined | null }> = [
    { label: "Created", short: "C", value: summary.created },
    { label: "Updated", short: "U", value: summary.updated },
    { label: "Tagged", short: "T", value: summary.tagged },
    { label: "Moved", short: "Mv", value: summary.moved },
    { label: "Copied", short: "Cp", value: summary.copied },
    { label: "Missing", short: "Ms", value: summary.missing },
    { label: "Renamed", short: "Rn", value: summary.renamed },
    { label: "Kept Dest", short: "Kd", value: summary.kept_destination },
    { label: "Skipped", short: "Sk", value: summary.skipped },
    { label: "Queued Probe", short: "Qp", value: summary.queued_probe },
    { label: "Queued Preview", short: "Qv", value: summary.queued_preview },
    { label: "Cleared Retry", short: "Cr", value: summary.cleared_redownload },
    { label: "Still Missing", short: "Sm", value: summary.still_missing },
    { label: "Flagged", short: "Fg", value: summary.total_flagged },
    { label: "Failed", short: "F", value: summary.failed },
  ];
  return entries.filter((entry) => typeof entry.value === "number");
}

function SectionContainer({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-neutral-800 bg-neutral-900/60 p-6">
      <h2 className="text-xl font-semibold text-neutral-100">{title}</h2>
      <div className="mt-4 space-y-4">{children}</div>
    </section>
  );
}

function QueueStateBlock({
  title,
  status,
}: {
  title: string;
  status: AdminQueueStatus["probe"] | AdminQueueStatus["preview"];
}) {
  return (
    <div className="space-y-2 rounded border border-neutral-800 bg-neutral-950/60 p-3 text-xs text-neutral-300">
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-semibold text-neutral-100">{title}</span>
        <span>Pending: {status.pending}</span>
        <span>In progress: {status.in_progress}</span>
        <span>Failed: {status.failed}</span>
      </div>
      {status.oldest_pending && (
        <p className="text-neutral-500">
          Oldest pending: {status.oldest_pending.filename} • {formatDate(status.oldest_pending.requested_at)}
        </p>
      )}
      {status.oldest_in_progress && (
        <p className="text-neutral-500">
          Oldest in progress: {status.oldest_in_progress.filename} • {formatDate(status.oldest_in_progress.started_at)}
        </p>
      )}
      {status.failed_samples.length > 0 && (
        <div className="space-y-1">
          <p className="text-red-300">Recent failures:</p>
          <ul className="list-disc space-y-1 pl-4 text-red-200">
            {status.failed_samples.slice(0, 3).map((sample) => (
              <li key={`${title}-${sample.media_id}`}>
                {sample.filename}: {sample.error ?? "unknown error"}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function TagManagerSection() {
  const queryClient = useQueryClient();
  const { data: tags = [], isLoading, isError } = useQuery({
    queryKey: ["tags"],
    queryFn: () => fetchTags(),
  });
  const [newTagName, setNewTagName] = useState("");
  const [drafts, setDrafts] = useState<Record<number, string>>({});

  useEffect(() => {
    setDrafts((current) => {
      const next = { ...current };
      for (const tag of tags) {
        if (!(tag.id in next)) {
          next[tag.id] = tag.name;
        }
      }
      return next;
    });
  }, [tags]);

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["tags"] });
    queryClient.invalidateQueries({ queryKey: ["media"] });
    queryClient.invalidateQueries({ queryKey: ["media", "facets"] });
  };

  const createMutation = useMutation({
    mutationFn: createTag,
    onSuccess: () => {
      setNewTagName("");
      invalidate();
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({ tagId, name }: { tagId: number; name: string }) => updateTag(tagId, { name }),
    onSuccess: invalidate,
  });

  const deleteMutation = useMutation({
    mutationFn: (tagId: number) => deleteTag(tagId),
    onSuccess: invalidate,
  });

  return (
    <div className="space-y-4 rounded border border-neutral-800 bg-neutral-900/50 p-4">
      <div>
        <h3 className="text-sm font-semibold text-neutral-100">Tags</h3>
        <p className="text-xs text-neutral-400">
          Create, rename, and remove reusable tags for gallery tagging.
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <label className="flex min-w-[240px] flex-1 flex-col text-xs text-neutral-300">
          New tag
          <input
            value={newTagName}
            onChange={(event) => setNewTagName(event.target.value)}
            className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-100 focus:border-neutral-500 focus:outline-none"
            placeholder="favorite-moment"
          />
        </label>
        <button
          type="button"
          onClick={() => createMutation.mutate({ name: newTagName.trim() })}
          disabled={!newTagName.trim() || createMutation.isLoading}
          className={cn(
            "rounded bg-emerald-600 px-3 py-2 text-xs font-medium text-white transition hover:bg-emerald-500",
            (!newTagName.trim() || createMutation.isLoading) && "cursor-not-allowed opacity-60",
          )}
        >
          {createMutation.isLoading ? "Creating..." : "Create tag"}
        </button>
      </div>

      {createMutation.isError && (
        <p className="text-xs text-red-400">
          {createMutation.error instanceof Error ? createMutation.error.message : "Failed to create tag."}
        </p>
      )}

      {isLoading && <p className="text-xs text-neutral-500">Loading tags...</p>}
      {isError && <p className="text-xs text-red-400">Failed to load tags.</p>}

      {!isLoading && !isError && (
        <div className="space-y-2">
          {tags.length === 0 ? (
            <p className="text-xs text-neutral-500">No tags defined yet.</p>
          ) : (
            tags.map((tag) => (
              <div
                key={tag.id}
                className="flex flex-wrap items-center gap-3 rounded border border-neutral-800 bg-neutral-950/60 px-3 py-2 text-xs text-neutral-300"
              >
                <input
                  value={drafts[tag.id] ?? tag.name}
                  onChange={(event) =>
                    setDrafts((current) => ({ ...current, [tag.id]: event.target.value }))
                  }
                  className="min-w-[180px] flex-1 rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-sm text-neutral-100"
                />
                <span className="text-neutral-500">Used {tag.usage_count} times</span>
                <button
                  type="button"
                  onClick={() => updateMutation.mutate({ tagId: tag.id, name: (drafts[tag.id] ?? "").trim() })}
                  disabled={!((drafts[tag.id] ?? "").trim()) || updateMutation.isLoading}
                  className="rounded border border-neutral-700 px-2 py-1 transition hover:border-neutral-500 hover:text-neutral-100 disabled:opacity-50"
                >
                  Save
                </button>
                <button
                  type="button"
                  onClick={() => deleteMutation.mutate(tag.id)}
                  disabled={deleteMutation.isLoading}
                  className="rounded border border-red-700/60 px-2 py-1 text-red-200 transition hover:border-red-500 hover:text-red-100 disabled:opacity-50"
                >
                  Delete
                </button>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
}

function ShortcutConfigSection({
  tags,
  shortcuts,
  modalShortcuts,
  onChange,
}: {
  tags: TagSummary[];
  shortcuts: TagShortcutBinding[];
  modalShortcuts: ModalShortcutBinding[];
  onChange: (bindings: TagShortcutBinding[]) => void;
}) {
  const [keyDraft, setKeyDraft] = useState("");
  const [tagDraft, setTagDraft] = useState("");
  const conflictsWithModalShortcut = modalShortcuts.some(
    (binding) => binding.key === normaliseShortcutKey(keyDraft),
  );

  useEffect(() => {
    if (!tagDraft && tags.length > 0) {
      setTagDraft(tags[0].name);
    }
  }, [tagDraft, tags]);

  const addShortcut = () => {
    const key = normaliseShortcutKey(keyDraft);
    const tagName = tagDraft.trim();
    if (!key || !tagName || modalShortcuts.some((binding) => binding.key === key)) return;
    const next = shortcuts.filter((entry) => entry.key !== key);
    next.push({ key, tag_name: tagName });
    next.sort((left, right) => left.key.localeCompare(right.key));
    onChange(next);
    setKeyDraft("");
  };

  return (
    <div className="space-y-4 rounded border border-neutral-800 bg-neutral-900/50 p-4">
      <div>
        <h3 className="text-sm font-semibold text-neutral-100">Tag Shortcuts</h3>
        <p className="text-xs text-neutral-400">
          These mappings work while the gallery modal is open. Triggering a shortcut toggles the mapped tag on the current media item.
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <label className="flex w-24 flex-col text-xs text-neutral-300">
          Key
          <input
            value={keyDraft}
            onChange={(event) => setKeyDraft(normaliseShortcutKey(event.target.value))}
            maxLength={1}
            className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-100 uppercase focus:border-neutral-500 focus:outline-none"
            placeholder="g"
          />
        </label>
        <label className="flex min-w-[220px] flex-1 flex-col text-xs text-neutral-300">
          Tag
          <select
            value={tagDraft}
            onChange={(event) => setTagDraft(event.target.value)}
            className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-100 focus:border-neutral-500 focus:outline-none"
          >
            {tags.length === 0 ? (
              <option value="">No tags available</option>
            ) : (
              tags.map((tag) => (
                <option key={tag.id} value={tag.name}>
                  {tag.name}
                </option>
              ))
            )}
          </select>
        </label>
        <button
          type="button"
          onClick={addShortcut}
          disabled={!normaliseShortcutKey(keyDraft) || !tagDraft.trim() || conflictsWithModalShortcut}
          className={cn(
            "rounded bg-sky-600 px-3 py-2 text-xs font-medium text-white transition hover:bg-sky-500",
            (!normaliseShortcutKey(keyDraft) || !tagDraft.trim() || conflictsWithModalShortcut) &&
              "cursor-not-allowed opacity-60",
          )}
        >
          Save mapping
        </button>
      </div>

      {conflictsWithModalShortcut && (
        <p className="text-xs text-amber-300">
          This key is already used by a modal action shortcut. Remove or change that modal binding first.
        </p>
      )}

      {shortcuts.length === 0 ? (
        <p className="text-xs text-neutral-500">No shortcut mappings yet.</p>
      ) : (
        <div className="space-y-2">
          {shortcuts.map((binding) => {
            const missing = !tags.some((tag) => tag.name === binding.tag_name);
            const conflicts = modalShortcuts.some((entry) => entry.key === binding.key);
            return (
              <div
                key={`${binding.key}:${binding.tag_name}`}
                className="flex flex-wrap items-center justify-between gap-3 rounded border border-neutral-800 bg-neutral-950/60 px-3 py-2 text-xs text-neutral-300"
              >
                <div className="flex items-center gap-3">
                  <span className="rounded border border-neutral-700 px-2 py-1 font-semibold uppercase text-neutral-100">
                    {binding.key}
                  </span>
                  <span>{binding.tag_name}</span>
                  {missing && <span className="text-amber-300">tag missing</span>}
                  {conflicts && <span className="text-amber-300">conflicts with modal action</span>}
                </div>
                <button
                  type="button"
                  onClick={() => onChange(shortcuts.filter((entry) => entry.key !== binding.key))}
                  className="rounded border border-neutral-700 px-2 py-1 transition hover:border-neutral-500 hover:text-neutral-100"
                >
                  Remove
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function formatModalShortcutAmount(binding: ModalShortcutBinding): string | null {
  const definition = getModalShortcutActionDefinition(binding.action);
  if (!definition?.amountMode || binding.amount == null) {
    return null;
  }

  if (definition.amountMode === "seconds") {
    const prefix = binding.amount > 0 ? "+" : "";
    return `${prefix}${binding.amount}s`;
  }

  const prefix = binding.amount > 0 ? "+" : "";
  return `${prefix}${binding.amount}%`;
}

function ModalShortcutConfigSection({
  shortcuts,
  tagShortcuts,
  onChange,
}: {
  shortcuts: ModalShortcutBinding[];
  tagShortcuts: TagShortcutBinding[];
  onChange: (bindings: ModalShortcutBinding[]) => void;
}) {
  const [keyDraft, setKeyDraft] = useState("");
  const [actionDraft, setActionDraft] = useState<ModalShortcutAction>(DEFAULT_MODAL_SHORTCUTS[0].action);
  const [amountDraft, setAmountDraft] = useState<string>(
    String(getModalShortcutActionDefinition(DEFAULT_MODAL_SHORTCUTS[0].action)?.defaultAmount ?? ""),
  );

  const actionDefinition = getModalShortcutActionDefinition(actionDraft);
  const conflictsWithTagShortcut = tagShortcuts.some(
    (binding) => binding.key === normaliseShortcutKey(keyDraft),
  );

  useEffect(() => {
    if (!actionDefinition?.amountMode) {
      setAmountDraft("");
      return;
    }
    setAmountDraft(String(actionDefinition.defaultAmount ?? ""));
  }, [actionDefinition?.amountMode, actionDefinition?.defaultAmount, actionDraft]);

  const addShortcut = () => {
    const key = normaliseShortcutKey(keyDraft);
    if (!key || !actionDefinition || conflictsWithTagShortcut) return;

    const next = shortcuts.filter((entry) => entry.key !== key);
    const binding: ModalShortcutBinding = { key, action: actionDraft };
    if (actionDefinition.amountMode) {
      const amount = Number(amountDraft);
      if (!Number.isFinite(amount)) return;
      binding.amount = amount;
    }
    next.push(binding);
    next.sort((left, right) => left.key.localeCompare(right.key));
    onChange(next);
    setKeyDraft("");
  };

  return (
    <div className="space-y-4 rounded border border-neutral-800 bg-neutral-900/50 p-4">
      <div>
        <h3 className="text-sm font-semibold text-neutral-100">Modal Action Shortcuts</h3>
        <p className="text-xs text-neutral-400">
          Configure single-key modal actions such as navigation and seek behavior. These bindings take precedence over tag shortcuts.
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <label className="flex w-24 flex-col text-xs text-neutral-300">
          Key
          <input
            value={keyDraft}
            onChange={(event) => setKeyDraft(normaliseShortcutKey(event.target.value))}
            maxLength={1}
            className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-100 uppercase focus:border-neutral-500 focus:outline-none"
            placeholder="j"
          />
        </label>
        <label className="flex min-w-[220px] flex-1 flex-col text-xs text-neutral-300">
          Action
          <select
            value={actionDraft}
            onChange={(event) => setActionDraft(event.target.value as ModalShortcutAction)}
            className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-100 focus:border-neutral-500 focus:outline-none"
          >
            {MODAL_SHORTCUT_ACTIONS.map((action) => (
              <option key={action.value} value={action.value}>
                {action.label}
              </option>
            ))}
          </select>
        </label>
        {actionDefinition?.amountMode && (
          <label className="flex w-36 flex-col text-xs text-neutral-300">
            {actionDefinition.amountMode === "seconds" ? "Seconds" : "Percent"}
            <input
              value={amountDraft}
              onChange={(event) => setAmountDraft(event.target.value)}
              type="number"
              step={actionDefinition.amountStep ?? 1}
              className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-100 focus:border-neutral-500 focus:outline-none"
            />
          </label>
        )}
        <button
          type="button"
          onClick={addShortcut}
          disabled={
            !normaliseShortcutKey(keyDraft) ||
            !actionDefinition ||
            conflictsWithTagShortcut ||
            (actionDefinition.amountMode && !Number.isFinite(Number(amountDraft)))
          }
          className={cn(
            "rounded bg-amber-600 px-3 py-2 text-xs font-medium text-white transition hover:bg-amber-500",
            (!normaliseShortcutKey(keyDraft) ||
              !actionDefinition ||
              conflictsWithTagShortcut ||
              (actionDefinition.amountMode && !Number.isFinite(Number(amountDraft)))) &&
              "cursor-not-allowed opacity-60",
          )}
        >
          Save action
        </button>
        <button
          type="button"
          onClick={() => onChange(DEFAULT_MODAL_SHORTCUTS)}
          className="rounded border border-neutral-700 px-3 py-2 text-xs transition hover:border-neutral-500 hover:text-neutral-100"
        >
          Reset defaults
        </button>
        <button
          type="button"
          onClick={() => onChange([])}
          className="rounded border border-neutral-700 px-3 py-2 text-xs transition hover:border-neutral-500 hover:text-neutral-100"
        >
          Clear all
        </button>
      </div>

      {actionDefinition && (
        <p className="text-xs text-neutral-500">{actionDefinition.description}</p>
      )}

      {conflictsWithTagShortcut && (
        <p className="text-xs text-amber-300">
          This key is already used by a tag shortcut. Remove or change that tag binding first.
        </p>
      )}

      {shortcuts.length === 0 ? (
        <p className="text-xs text-neutral-500">No modal action shortcuts configured.</p>
      ) : (
        <div className="space-y-2">
          {shortcuts.map((binding) => {
            const definition = getModalShortcutActionDefinition(binding.action);
            const amountLabel = formatModalShortcutAmount(binding);
            const conflicts = tagShortcuts.some((entry) => entry.key === binding.key);
            return (
              <div
                key={`${binding.key}:${binding.action}`}
                className="flex flex-wrap items-center justify-between gap-3 rounded border border-neutral-800 bg-neutral-950/60 px-3 py-2 text-xs text-neutral-300"
              >
                <div className="flex flex-wrap items-center gap-3">
                  <span className="rounded border border-neutral-700 px-2 py-1 font-semibold uppercase text-neutral-100">
                    {binding.key}
                  </span>
                  <span>{definition?.label ?? binding.action}</span>
                  {amountLabel && <span className="text-neutral-500">{amountLabel}</span>}
                  {conflicts && <span className="text-amber-300">conflicts with tag shortcut</span>}
                </div>
                <button
                  type="button"
                  onClick={() => onChange(shortcuts.filter((entry) => entry.key !== binding.key))}
                  className="rounded border border-neutral-700 px-2 py-1 transition hover:border-neutral-500 hover:text-neutral-100"
                >
                  Remove
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function QueueStatusSection({
  libraryId,
  onJobCreated,
}: {
  libraryId?: number;
  onJobCreated: (job: Job) => void;
}) {
  const queryClient = useQueryClient();
  const queueQuery = useQuery({
    queryKey: ["admin", "queue-status"],
    queryFn: fetchQueueStatus,
    refetchInterval: 5000,
  });

  const retryMutation = useMutation({
    mutationFn: () => retryFlaggedRedownload(libraryId != null ? { library_id: libraryId } : {}),
    onSuccess: (job) => {
      onJobCreated(job);
      queryClient.invalidateQueries({ queryKey: ["admin", "queue-status"] });
      queryClient.invalidateQueries({ queryKey: ["media"] });
    },
  });

  return (
    <div className="space-y-4 rounded border border-neutral-800 bg-neutral-900/50 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-neutral-100">Worker Queues</h3>
          <p className="text-xs text-neutral-400">
            Probe, preview, and flagged re-download state for the current app.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => queueQuery.refetch()}
            className="rounded border border-neutral-700 px-2 py-1 text-xs transition hover:border-neutral-500 hover:text-neutral-100"
          >
            Refresh
          </button>
          <button
            type="button"
            onClick={() => retryMutation.mutate()}
            disabled={retryMutation.isLoading}
            className={cn(
              "rounded bg-amber-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-amber-500",
              retryMutation.isLoading && "cursor-not-allowed opacity-60",
            )}
          >
            {retryMutation.isLoading ? "Queueing..." : "Retry flagged media"}
          </button>
        </div>
      </div>

      {queueQuery.isLoading && <p className="text-xs text-neutral-500">Loading queue status...</p>}
      {queueQuery.isError && <p className="text-xs text-red-400">Failed to load queue status.</p>}

      {queueQuery.data && (
        <div className="grid gap-3 lg:grid-cols-3">
          <QueueStateBlock title="Probe Queue" status={queueQuery.data.probe} />
          <QueueStateBlock title="Preview Queue" status={queueQuery.data.preview} />
          <div className="space-y-2 rounded border border-neutral-800 bg-neutral-950/60 p-3 text-xs text-neutral-300">
            <div className="flex flex-wrap items-center gap-3">
              <span className="font-semibold text-neutral-100">Re-download Queue</span>
              <span>Flagged: {queueQuery.data.redownload.flagged}</span>
            </div>
            {queueQuery.data.redownload.recent_samples.length > 0 ? (
              <ul className="list-disc space-y-1 pl-4 text-neutral-400">
                {queueQuery.data.redownload.recent_samples.slice(0, 3).map((sample) => (
                  <li key={`redownload-${sample.media_id}`}>
                    {sample.filename}: {sample.error ?? "manual review"}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-neutral-500">No flagged media right now.</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

type ConflictDecisionMap = Record<string, ConflictResolution>;

function ConflictTable({
  title,
  conflicts,
  total,
  decisions,
  onDecisionChange,
}: {
  title: string;
  conflicts: ConflictPreviewEntry[];
  total: number;
  decisions: ConflictDecisionMap;
  onDecisionChange: (entry: ConflictPreviewEntry, update: Partial<ConflictResolution>) => void;
}) {
  if (conflicts.length === 0) {
    return (
      <div className="rounded border border-neutral-800 bg-neutral-950/60 px-3 py-2 text-xs text-neutral-400">
        {title}: no conflicts detected.
      </div>
    );
  }

  return (
    <div className="space-y-2 rounded border border-neutral-800 bg-neutral-950/60 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-neutral-400">
        <span>{title}</span>
        <span>
          Showing {conflicts.length} of {total}
        </span>
      </div>
      <div className="overflow-x-auto">
        <table className="min-w-full text-left text-xs text-neutral-300">
          <thead className="text-[11px] uppercase tracking-wide text-neutral-500">
            <tr>
              <th className="pb-2 pr-3">Source</th>
              <th className="pb-2 pr-3">Destination</th>
              <th className="pb-2 pr-3">Action</th>
            </tr>
          </thead>
          <tbody className="space-y-2">
            {conflicts.map((entry) => {
              const decision =
                decisions[entry.conflict_id] ??
                ({
                  conflict_id: entry.conflict_id,
                  action: "keep_source",
                } satisfies ConflictResolution);
              return (
                <tr key={entry.conflict_id} className="border-t border-neutral-900">
                  <td className="py-2 pr-3 align-top">
                    <div className="font-medium text-neutral-100" title={entry.source_path}>
                      {entry.source_path}
                    </div>
                    <div className="text-[11px] text-neutral-500">
                      {formatBytes(entry.source_size)} • {formatDate(entry.source_modified)}
                    </div>
                  </td>
                  <td className="py-2 pr-3 align-top">
                    <div className="font-medium text-neutral-100" title={entry.destination_path}>
                      {entry.destination_path}
                    </div>
                    <div className="text-[11px] text-neutral-500">
                      {formatBytes(entry.destination_size)} • {formatDate(entry.destination_modified)}
                    </div>
                  </td>
                  <td className="py-2 pr-3 align-top">
                    <div className="flex flex-col gap-2">
                      <select
                        value={decision.action}
                        onChange={(event) =>
                          onDecisionChange(entry, {
                            action: event.target.value as ConflictResolution["action"],
                            rename_to: decision.rename_to ?? null,
                          })
                        }
                        className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-xs text-neutral-100"
                      >
                        <option value="keep_destination">Keep destination</option>
                        <option value="keep_source">Replace with source</option>
                        <option value="keep_both">Keep both (rename)</option>
                      </select>
                      {decision.action === "keep_both" && (
                        <input
                          value={decision.rename_to ?? ""}
                          onChange={(event) =>
                            onDecisionChange(entry, { rename_to: event.target.value })
                          }
                          placeholder="Optional rename (leave empty for auto)"
                          className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-xs text-neutral-100"
                        />
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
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
  const [importSourcePath, setImportSourcePath] = useState<string>("");
  const [importPreserveStructure, setImportPreserveStructure] = useState<boolean>(true);
  const [importConflictStrategy, setImportConflictStrategy] = useState<
    "rename" | "overwrite" | "skip"
  >("rename");
  const [importManualConflicts, setImportManualConflicts] = useState<boolean>(true);
  const [importConflictPreview, setImportConflictPreview] = useState<ConflictPreviewEntry[]>([]);
  const [importConflictTotal, setImportConflictTotal] = useState<number>(0);
  const [importConflictDecisions, setImportConflictDecisions] = useState<ConflictDecisionMap>({});
  const [migrateDestinationPath, setMigrateDestinationPath] = useState<string>("");
  const [migrateConflictStrategy, setMigrateConflictStrategy] = useState<
    "rename" | "overwrite" | "skip"
  >("rename");
  const [migrateMergeDestination, setMigrateMergeDestination] = useState<boolean>(true);
  const [migrateManualConflicts, setMigrateManualConflicts] = useState<boolean>(true);
  const [migrateMergeIntoExisting, setMigrateMergeIntoExisting] = useState<boolean>(true);
  const [migrateConflictPreview, setMigrateConflictPreview] = useState<ConflictPreviewEntry[]>([]);
  const [migrateConflictTotal, setMigrateConflictTotal] = useState<number>(0);
  const [migrateConflictDecisions, setMigrateConflictDecisions] = useState<ConflictDecisionMap>({});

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

  const cleanMissingMutation = useMutation({
    mutationFn: () => cleanMissing(library.id),
    onSuccess: (job) => {
      onScan(job);
      queryClient.invalidateQueries({ queryKey: ["libraries"] });
    },
  });

  const handleCleanMissing = () => {
    const confirmed = window.confirm(
      "This will re-check all files in the library and remove entries that are missing. It can take a while. Continue?",
    );
    if (!confirmed) return;
    cleanMissingMutation.mutate({ check_all: true });
  };

  const importPreviewMutation = useMutation({
    mutationFn: () =>
      previewImportConflicts(library.id, {
        source_path: importSourcePath.trim(),
        preserve_structure: importPreserveStructure,
        limit: 200,
      }),
    onSuccess: (data) => {
      setImportConflictPreview(data.conflicts);
      setImportConflictTotal(data.total);
      setImportConflictDecisions(() => {
        const next: ConflictDecisionMap = {};
        data.conflicts.forEach((entry) => {
          next[entry.conflict_id] = {
            conflict_id: entry.conflict_id,
            action: "keep_source",
          };
        });
        return next;
      });
    },
  });

  const importMutation = useMutation({
    mutationFn: (payload: {
      source_path: string;
      move: boolean;
      conflict: "rename" | "overwrite" | "skip";
      preserve_structure: boolean;
      conflict_resolutions?: ConflictResolution[];
    }) => importLibraryFolder(library.id, payload),
    onSuccess: (job) => {
      onScan(job);
      queryClient.invalidateQueries({ queryKey: ["libraries"] });
    },
  });

  const migratePreviewMutation = useMutation({
    mutationFn: () =>
      previewMigrateConflicts(library.id, {
        destination_path: migrateDestinationPath.trim(),
        limit: 200,
        allow_existing_root: migrateMergeIntoExisting,
      }),
    onSuccess: (data) => {
      setMigrateConflictPreview(data.conflicts);
      setMigrateConflictTotal(data.total);
      setMigrateConflictDecisions(() => {
        const next: ConflictDecisionMap = {};
        data.conflicts.forEach((entry) => {
          next[entry.conflict_id] = {
            conflict_id: entry.conflict_id,
            action: "keep_source",
          };
        });
        return next;
      });
    },
  });

  const migrateMutation = useMutation({
    mutationFn: (payload: {
      destination_path: string;
      conflict: "rename" | "overwrite";
      update_library_paths: boolean;
      merge_destination: boolean;
      conflict_resolutions?: ConflictResolution[];
    }) => migrateLibrary(library.id, payload),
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

  const handleImportDecisionChange = (
    entry: ConflictPreviewEntry,
    update: Partial<ConflictResolution>,
  ) => {
    setImportConflictDecisions((current) => {
      const existing = current[entry.conflict_id] ?? {
        conflict_id: entry.conflict_id,
        action: "keep_source",
      };
      const next: ConflictResolution = {
        ...existing,
        ...update,
        conflict_id: entry.conflict_id,
      };
      if (next.action !== "keep_both") {
        next.rename_to = null;
      }
      return { ...current, [entry.conflict_id]: next };
    });
  };

  const handleMigrateDecisionChange = (
    entry: ConflictPreviewEntry,
    update: Partial<ConflictResolution>,
  ) => {
    setMigrateConflictDecisions((current) => {
      const existing = current[entry.conflict_id] ?? {
        conflict_id: entry.conflict_id,
        action: "keep_source",
      };
      const next: ConflictResolution = {
        ...existing,
        ...update,
        conflict_id: entry.conflict_id,
      };
      if (next.action !== "keep_both") {
        next.rename_to = null;
      }
      return { ...current, [entry.conflict_id]: next };
    });
  };

  const buildConflictResolutions = (decisions: ConflictDecisionMap): ConflictResolution[] =>
    Object.values(decisions).map((entry) => ({
      conflict_id: entry.conflict_id,
      action: entry.action,
      rename_to: entry.rename_to && entry.rename_to.trim().length > 0 ? entry.rename_to.trim() : null,
    }));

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
            onClick={() =>
              scanMutation.mutate({
                paths: library.paths.map((p) => ({ path: p.path, recursive: p.recursive })),
                mark_missing: false,
                apply_preference_to_existing: false,
              })
            }
            className="rounded border border-blue-500/60 px-3 py-1.5 text-sm font-medium text-blue-100 hover:border-blue-400 hover:text-white"
            disabled={scanMutation.isLoading}
            title="Only detect new or changed files (do not mark missing)"
          >
            Rescan (changes only)
          </button>
          <button
            onClick={handleCleanMissing}
            className="rounded border border-amber-500/60 px-3 py-1.5 text-sm font-medium text-amber-100 hover:border-amber-400 hover:text-white"
            disabled={cleanMissingMutation.isLoading}
            title="Remove missing entries from the database"
          >
            {cleanMissingMutation.isLoading ? "Cleaning..." : "Clean missing"}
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
        {cleanMissingMutation.isError && (
          <p className="text-xs text-red-400">Failed to start clean-missing job.</p>
        )}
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

      <div className="mt-6 grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded border border-neutral-800 bg-neutral-900/50 p-4">
          <div>
            <h4 className="text-sm font-semibold text-neutral-100">Import Folder</h4>
            <p className="text-xs text-neutral-400">
              Move files into this library root and ingest metadata.
            </p>
            <p className="mt-1 text-[11px] text-neutral-500">
              Use the dry run first to preview conflicts without moving files.
            </p>
          </div>
          <label className="flex flex-col text-xs text-neutral-300">
            Source path
            <input
              className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-2 py-1.5 text-sm text-neutral-100 focus:border-neutral-500 focus:outline-none"
              value={importSourcePath}
              onChange={(event) => {
                setImportSourcePath(event.target.value);
                setImportConflictPreview([]);
                setImportConflictTotal(0);
                setImportConflictDecisions({});
              }}
              placeholder="D:/Incoming"
            />
          </label>
          <div className="flex flex-wrap items-center gap-3 text-xs text-neutral-300">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={importPreserveStructure}
                onChange={(event) => {
                  setImportPreserveStructure(event.target.checked);
                  setImportConflictPreview([]);
                  setImportConflictTotal(0);
                  setImportConflictDecisions({});
                }}
              />
              Preserve folder structure
            </label>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked disabled />
              Move files (not copy)
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs text-neutral-300">
            <label className="flex items-center gap-2">
              Conflict strategy
              <select
                value={importConflictStrategy}
                onChange={(event) =>
                  setImportConflictStrategy(event.target.value as "rename" | "overwrite" | "skip")
                }
                className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-xs text-neutral-100"
              >
                <option value="rename">Rename (keep both)</option>
                <option value="overwrite">Overwrite destination</option>
                <option value="skip">Skip source file</option>
              </select>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={importManualConflicts}
                onChange={(event) => setImportManualConflicts(event.target.checked)}
              />
              Manual conflict table
            </label>
          </div>
          {importManualConflicts && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2 text-xs text-neutral-400">
                <button
                  type="button"
                  onClick={() => importPreviewMutation.mutate()}
                  disabled={!importSourcePath.trim() || importPreviewMutation.isLoading}
                  className={cn(
                    "rounded border border-neutral-700 px-2 py-1 text-xs text-neutral-200 transition hover:border-neutral-500",
                    (!importSourcePath.trim() || importPreviewMutation.isLoading) &&
                      "cursor-not-allowed opacity-60",
                  )}
                >
                  {importPreviewMutation.isLoading ? "Running dry run..." : "Dry run import"}
                </button>
                {importPreviewMutation.isError && (
                  <span className="text-red-400">Failed to load conflicts.</span>
                )}
                {importPreviewMutation.isSuccess && importConflictTotal === 0 && (
                  <span>Dry run complete: no conflicts detected.</span>
                )}
              </div>
              {importConflictPreview.length > 0 && (
                <ConflictTable
                  title="Import conflicts"
                  conflicts={importConflictPreview}
                  total={importConflictTotal}
                  decisions={importConflictDecisions}
                  onDecisionChange={handleImportDecisionChange}
                />
              )}
            </div>
          )}
          <button
            type="button"
            onClick={() =>
              importMutation.mutate({
                source_path: importSourcePath.trim(),
                move: true,
                conflict: importConflictStrategy,
                preserve_structure: importPreserveStructure,
                conflict_resolutions: importManualConflicts
                  ? buildConflictResolutions(importConflictDecisions)
                  : undefined,
              })
            }
            disabled={!importSourcePath.trim() || importMutation.isLoading}
            className={cn(
              "rounded bg-emerald-600 px-3 py-2 text-xs font-medium text-white transition hover:bg-emerald-500",
              (!importSourcePath.trim() || importMutation.isLoading) &&
                "cursor-not-allowed opacity-60",
            )}
          >
            {importMutation.isLoading ? "Importing..." : "Import folder"}
          </button>
          {importMutation.isError && (
            <p className="text-xs text-red-400">Failed to start import job.</p>
          )}
        </div>

        <div className="space-y-3 rounded border border-neutral-800 bg-neutral-900/50 p-4">
          <div>
            <h4 className="text-sm font-semibold text-neutral-100">Migrate Library</h4>
            <p className="text-xs text-neutral-400">
              Move existing library items to a new root and optionally merge destination files.
            </p>
            <p className="mt-1 text-[11px] text-neutral-500">
              Use the dry run first to preview conflicts and merge behavior before moving files.
            </p>
          </div>
          <label className="flex flex-col text-xs text-neutral-300">
            Destination path
            <input
              className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-2 py-1.5 text-sm text-neutral-100 focus:border-neutral-500 focus:outline-none"
              value={migrateDestinationPath}
              onChange={(event) => {
                setMigrateDestinationPath(event.target.value);
                setMigrateConflictPreview([]);
                setMigrateConflictTotal(0);
                setMigrateConflictDecisions({});
              }}
              placeholder="E:/Media/NewRoot"
            />
          </label>
          <div className="flex flex-wrap items-center gap-3 text-xs text-neutral-300">
            <label className="flex items-center gap-2">
              Conflict strategy
              <select
                value={migrateConflictStrategy}
                onChange={(event) =>
                  setMigrateConflictStrategy(event.target.value as "rename" | "overwrite" | "skip")
                }
                className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-xs text-neutral-100"
              >
                <option value="rename">Rename (keep both)</option>
                <option value="overwrite">Overwrite destination</option>
                <option value="skip">Do nothing (skip conflicts)</option>
              </select>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={migrateMergeDestination}
                onChange={(event) => setMigrateMergeDestination(event.target.checked)}
              />
              Merge destination into library
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={migrateMergeIntoExisting}
                onChange={(event) => setMigrateMergeIntoExisting(event.target.checked)}
              />
              Merge into existing library if destination is owned
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={migrateManualConflicts}
                onChange={(event) => setMigrateManualConflicts(event.target.checked)}
              />
              Manual conflict table
            </label>
          </div>
          {migrateManualConflicts && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2 text-xs text-neutral-400">
                <button
                  type="button"
                  onClick={() => migratePreviewMutation.mutate()}
                  disabled={!migrateDestinationPath.trim() || migratePreviewMutation.isLoading}
                  className={cn(
                    "rounded border border-neutral-700 px-2 py-1 text-xs text-neutral-200 transition hover:border-neutral-500",
                    (!migrateDestinationPath.trim() || migratePreviewMutation.isLoading) &&
                      "cursor-not-allowed opacity-60",
                  )}
                >
                  {migratePreviewMutation.isLoading ? "Running dry run..." : "Dry run migration"}
                </button>
                {migratePreviewMutation.isError && (
                  <span className="text-red-400">Failed to load conflicts.</span>
                )}
                {migratePreviewMutation.isSuccess && migrateConflictTotal === 0 && (
                  <span>Dry run complete: no conflicts detected.</span>
                )}
              </div>
              {migrateConflictPreview.length > 0 && (
                <ConflictTable
                  title="Migration conflicts"
                  conflicts={migrateConflictPreview}
                  total={migrateConflictTotal}
                  decisions={migrateConflictDecisions}
                  onDecisionChange={handleMigrateDecisionChange}
                />
              )}
            </div>
          )}
          <button
            type="button"
            onClick={() =>
              migrateMutation.mutate({
                destination_path: migrateDestinationPath.trim(),
                conflict: migrateConflictStrategy,
                update_library_paths: true,
                merge_destination: migrateMergeDestination,
                merge_into_existing: migrateMergeIntoExisting,
                conflict_resolutions: migrateManualConflicts
                  ? buildConflictResolutions(migrateConflictDecisions)
                  : undefined,
              })
            }
            disabled={!migrateDestinationPath.trim() || migrateMutation.isLoading}
            className={cn(
              "rounded bg-amber-600 px-3 py-2 text-xs font-medium text-white transition hover:bg-amber-500",
              (!migrateDestinationPath.trim() || migrateMutation.isLoading) &&
                "cursor-not-allowed opacity-60",
            )}
          >
            {migrateMutation.isLoading ? "Migrating..." : "Migrate library"}
          </button>
          {migrateMutation.isError && (
            <p className="text-xs text-red-400">Failed to start migration job.</p>
          )}
        </div>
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
  const progressLabel =
    total > 0
      ? `${progress}/${total} (${percentage}%)`
      : progress > 0
        ? `Discovering... ${progress} checked`
        : "Preparing...";

  return (
    <div className="rounded border border-neutral-800 bg-neutral-950/60 px-4 py-3 text-sm text-neutral-200">
      <div className="flex items-center justify-between">
        <div>
          <p className="font-medium text-neutral-100">
            Job #{job.id} <span className="text-xs text-neutral-500">({job.type})</span>
          </p>
          <p className="text-xs text-neutral-400">Status: {status}</p>
        </div>
        <div className="text-xs text-neutral-400">{progressLabel}</div>
      </div>
      {job.error && <p className="mt-2 text-xs text-red-400">{job.error}</p>}
      {job.result?.summary && (
        <div className="mt-2 grid grid-cols-3 gap-2 text-xs text-neutral-300">
          {buildJobSummary(job.result.summary).map((entry) => (
            <div key={entry.label}>
              {entry.label}: {entry.value}
            </div>
          ))}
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
  const { data: tags = [] } = useQuery({
    queryKey: ["tags"],
    queryFn: () => fetchTags(),
  });

  const [activeJobIds, setActiveJobIds] = useState<number[]>([]);
  const [recentJobs, setRecentJobs] = useState<Job[]>([]);
  const [tagShortcuts, setTagShortcuts] = useState<TagShortcutBinding[]>(() => loadTagShortcuts());
  const [modalShortcuts, setModalShortcuts] = useState<ModalShortcutBinding[]>(() => loadModalShortcuts());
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

  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(TAG_SHORTCUTS_STORAGE_KEY, JSON.stringify(tagShortcuts));
  }, [tagShortcuts]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(MODAL_SHORTCUTS_STORAGE_KEY, JSON.stringify(modalShortcuts));
  }, [modalShortcuts]);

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
          <GallerySection
            libraries={libraries}
            tagShortcuts={tagShortcuts}
            modalShortcuts={modalShortcuts}
          />
        </SectionContainer>

        <SectionContainer title="Configuration">
          <TagManagerSection />
          <ShortcutConfigSection
            tags={tags}
            shortcuts={tagShortcuts}
            modalShortcuts={modalShortcuts}
            onChange={setTagShortcuts}
          />
          <ModalShortcutConfigSection
            shortcuts={modalShortcuts}
            tagShortcuts={tagShortcuts}
            onChange={setModalShortcuts}
          />
          <QueueStatusSection onJobCreated={handleJobCreated} />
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
                    <p className="font-medium text-neutral-100">
                      Job #{job.id} <span className="text-xs text-neutral-500">({job.type})</span>
                    </p>
                    <p className="text-xs text-neutral-400">Status: {job.status}</p>
                  </div>
                  {job.result?.summary && (
                    <div className="text-xs text-neutral-400">
                      {buildJobSummary(job.result.summary)
                        .map((entry) => `${entry.short}:${entry.value}`)
                        .join(" / ")}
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
















