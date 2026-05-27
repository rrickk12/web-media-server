import type { ChangeEvent, Dispatch, ReactNode, SetStateAction } from "react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  type FacetCount,
  type Library,
  type MediaClassification,
  type MediaFacets,
  type MediaListParams,
  type MediaItem,
  type MediaKind,
  type MediaPage,
  type MediaPreference,
  type MediaUpdatePayload,
  type TagSummary,
  type TrashDislikedSummary,
  type ShuffleRerollRequest,
  type ShuffleRerollResponse,
  API_BASE_URL,
  clearMediaRedownload,
  fetchTags,
  fetchMedia,
  fetchMediaFacets,
  flagMediaForRedownload,
  trashDislikedMedia,
  toggleMediaTag,
  updateMedia,
  rerollShuffleKeys,
} from "../../lib/api";
import {
  type ModalShortcutBinding,
  type TagShortcutBinding,
} from "../../lib/shortcuts";

const SHUFFLE_ENABLED_KEY = "gallery.shuffle.enabled";
const SHUFFLE_SEED_KEY = "gallery.shuffle.seed";
const DEFAULT_PAGE_SIZE = 48;
const PAGE_SIZE_OPTIONS = [24, 48, 96, 144, 192, 240, 288, 336, 384, 432, 480];
const MODAL_VOLUME_KEY = "gallery.modal.volume";
const MODAL_MUTED_KEY = "gallery.modal.muted";
const MODAL_DELAY_KEY = "gallery.modal.autoadvance.delay";
const MODAL_AUTO_ADVANCE_KEY = "gallery.modal.autoadvance.enabled";
const DEFAULT_AUTO_ADVANCE_DELAY_MS = 5000;
const AUTO_ADVANCE_OPTIONS_MS = [3000, 5000, 10000, 15000, 30000];
const TRASH_DETAIL_LIMIT = 5;
const MODAL_NEIGHBOR_PRELOAD_DELAY_MS = 250;
const NEXT_PAGE_PREFETCH_DELAY_MS = 750;
const FACETS_STALE_TIME_MS = 5 * 60 * 1000;
const VIDEO_PREVIEW_RETRY_DELAY_MS = 8000;
const VIDEO_PREVIEW_MAX_RETRIES = 1;

const SORT_OPTIONS = [
  { value: "created_at:desc", label: "Newest first" },
  { value: "created_at:asc", label: "Oldest first" },
  { value: "filename:asc", label: "Name A-Z" },
  { value: "filename:desc", label: "Name Z-A" },
  { value: "size_bytes:desc", label: "Largest first" },
  { value: "size_bytes:asc", label: "Smallest first" },
] as const;

function formatDurationSeconds(durationMs: number | null | undefined): string | null {
  if (durationMs == null || durationMs <= 0) return null;
  const totalSeconds = Math.round(durationMs / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  if (minutes <= 0) {
    return `${seconds}s`;
  }
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

function isGalleryDebugEnabled(): boolean {
  if (!import.meta.env.DEV || typeof window === "undefined") {
    return false;
  }
  return (
    window.location.search.includes("galleryDebug=1") ||
    window.localStorage.getItem("gallery.debug") === "true"
  );
}

function resolveApiUrl(path: string | null | undefined, apiBaseUrl: string): string | null {
  if (!path) return null;
  const normalisedPath = path.replace(/\\/g, "/");
  try {
    return new URL(normalisedPath, apiBaseUrl).toString();
  } catch {
    if (/^https?:\/\//i.test(normalisedPath)) {
      return normalisedPath;
    }
    try {
      const baseUrl = new URL(apiBaseUrl);
      const origin = baseUrl.origin;
      const basePath = baseUrl.pathname.replace(/\/$/, "");
      if (normalisedPath.startsWith("/")) {
        return `${origin}${normalisedPath}`;
      }
      const prefix = basePath ? `${basePath}/` : "/";
      return `${origin}${prefix}${normalisedPath}`;
    } catch {
      const trimmedBase = apiBaseUrl.replace(/\/$/, "");
      return `${trimmedBase}/${normalisedPath}`;
    }
  }
}

function useDebouncedValue<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);

  return debounced;
}

function TogglePill({
  active,
  label,
  count,
  onClick,
}: {
  active: boolean;
  label: string;
  count?: number;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded-full border px-3 py-1 text-xs transition ${
        active
          ? "border-emerald-400 bg-emerald-400/20 text-emerald-200"
          : "border-neutral-700 text-neutral-400 hover:border-neutral-500 hover:text-neutral-100"
      }`}
    >
      <span>{label}</span>
      {typeof count === "number" && (
        <span className="ml-1 text-[10px] uppercase tracking-wide text-neutral-500">{count}</span>
      )}
    </button>
  );
}

function SectionGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="space-y-2">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-neutral-500">{title}</h3>
      <div className="flex flex-wrap gap-2">{children}</div>
    </div>
  );
}

interface EnrichedMedia {
  item: MediaItem;
  previewUrl: string | null;
  fileUrl: string | null;
  preference: MediaPreference;
}

interface MediaUpdateMutationVariables {
  mediaId: number;
  payload: MediaUpdatePayload;
}

interface MediaUpdateMutationContext {
  previousFacets: Array<[readonly unknown[], MediaFacets | undefined]>;
  previousItem: MediaItem | null;
  previousPages: Array<[readonly unknown[], MediaPage | undefined]>;
}

function applyMediaUpdate(item: MediaItem, payload: MediaUpdatePayload): MediaItem {
  const nextPreference = payload.preference ?? item.preference;
  const nextClassification = payload.classification ?? item.classification;
  if (
    nextPreference === item.preference &&
    nextClassification === item.classification
  ) {
    return item;
  }
  return {
    ...item,
    preference: nextPreference,
    classification: nextClassification,
  };
}

function updateMediaPageItem(
  page: MediaPage | undefined,
  mediaId: number,
  updater: (item: MediaItem) => MediaItem,
): MediaPage | undefined {
  if (!page) return page;
  let changed = false;
  const items = page.items.map((item) => {
    if (item.id !== mediaId) {
      return item;
    }
    const nextItem = updater(item);
    changed = changed || nextItem !== item;
    return nextItem;
  });
  if (!changed) {
    return page;
  }
  return {
    ...page,
    items,
  };
}

function getGalleryQueryParams(queryKey: readonly unknown[]): MediaListParams | null {
  if (queryKey[0] !== "media" || queryKey[1] !== "gallery") {
    return null;
  }
  const params = queryKey[2];
  if (params == null || typeof params !== "object") {
    return null;
  }
  return params as MediaListParams;
}

function matchesGalleryFilters(item: MediaItem, params: MediaListParams): boolean {
  if (params.library_id != null && item.library_id !== params.library_id) {
    return false;
  }
  if (params.folders?.length) {
    const folder = (item.relative_dir ?? ".").toLowerCase();
    const folders = params.folders.map((value) => value.toLowerCase());
    if (!folders.includes(folder)) {
      return false;
    }
  }
  if (params.kinds?.length && !params.kinds.includes(item.kind)) {
    return false;
  }
  if (params.preferences?.length && !params.preferences.includes(item.preference)) {
    return false;
  }
  if (
    params.classifications?.length &&
    !params.classifications.includes(item.classification)
  ) {
    return false;
  }
  if (params.tags?.length) {
    const itemTags = new Set(item.tags.map((value) => value.toLowerCase()));
    const matchesAnyTag = params.tags.some((value) => itemTags.has(value.toLowerCase()));
    if (!matchesAnyTag) {
      return false;
    }
  }
  if (typeof params.is_missing === "boolean" && item.is_missing !== params.is_missing) {
    return false;
  }
  if (params.search?.trim()) {
    const term = params.search.trim().toLowerCase();
    const haystacks = [item.filename, item.path];
    if (!haystacks.some((value) => value.toLowerCase().includes(term))) {
      return false;
    }
  }
  return true;
}

function updateMediaPageForQuery(
  page: MediaPage | undefined,
  queryKey: readonly unknown[],
  mediaId: number,
  updater: (item: MediaItem) => MediaItem,
): MediaPage | undefined {
  if (!page) return page;

  const matchIndex = page.items.findIndex((item) => item.id === mediaId);
  if (matchIndex < 0) {
    return page;
  }

  const currentItem = page.items[matchIndex];
  const nextItem = updater(currentItem);
  const params = getGalleryQueryParams(queryKey);
  if (!params || matchesGalleryFilters(nextItem, params)) {
    return updateMediaPageItem(page, mediaId, () => nextItem);
  }

  const items = page.items.filter((item) => item.id !== mediaId);
  const total = Math.max(page.total - 1, 0);
  const offset = Math.max((page.page - 1) * page.page_size, 0);

  return {
    ...page,
    items,
    total,
    has_previous: page.page > 1 && total > 0,
    has_next: offset + items.length < total,
  };
}

function findMediaItem(
  pages: Array<[readonly unknown[], MediaPage | undefined]>,
  mediaId: number,
): MediaItem | null {
  for (const [, page] of pages) {
    const found = page?.items.find((item) => item.id === mediaId);
    if (found) {
      return found;
    }
  }
  return null;
}

function updateTagFacetCounts(
  facets: FacetCount[],
  previousTags: string[],
  nextTags: string[],
): FacetCount[] {
  const previous = new Set(previousTags);
  const next = new Set(nextTags);
  if (
    previous.size === next.size &&
    Array.from(previous).every((value) => next.has(value))
  ) {
    return facets;
  }

  const counts = new Map(facets.map((facet) => [facet.value, facet.count]));
  for (const tag of previous) {
    if (next.has(tag)) continue;
    const count = counts.get(tag) ?? 0;
    if (count <= 1) {
      counts.delete(tag);
    } else {
      counts.set(tag, count - 1);
    }
  }
  for (const tag of next) {
    if (previous.has(tag)) continue;
    counts.set(tag, (counts.get(tag) ?? 0) + 1);
  }

  return Array.from(counts.entries())
    .map(([value, count]) => ({ value, count }))
    .sort((left, right) => right.count - left.count || left.value.localeCompare(right.value));
}

function updateFacetCounts(
  facets: FacetCount[],
  previousValue: string,
  nextValue: string,
): FacetCount[] {
  if (previousValue === nextValue) {
    return facets;
  }

  const counts = new Map(facets.map((facet) => [facet.value, facet.count]));
  const previousCount = counts.get(previousValue) ?? 0;
  if (previousCount <= 1) {
    counts.delete(previousValue);
  } else {
    counts.set(previousValue, previousCount - 1);
  }
  counts.set(nextValue, (counts.get(nextValue) ?? 0) + 1);

  return Array.from(counts.entries())
    .map(([value, count]) => ({ value, count }))
    .sort((left, right) => right.count - left.count || left.value.localeCompare(right.value));
}

function queryMatchesFacetLibrary(queryKey: readonly unknown[], libraryId: number): boolean {
  if (queryKey[0] !== "media" || queryKey[1] !== "facets") {
    return false;
  }
  const scope = queryKey[2];
  return scope === "all" || scope === libraryId;
}

function updateMediaFacets(
  facets: MediaFacets | undefined,
  previousItem: MediaItem,
  nextItem: MediaItem,
): MediaFacets | undefined {
  if (!facets) return facets;

  const preferences = updateFacetCounts(
    facets.preferences,
    previousItem.preference,
    nextItem.preference,
  );
  const classifications = updateFacetCounts(
    facets.classifications,
    previousItem.classification,
    nextItem.classification,
  );
  const tags = updateTagFacetCounts(
    facets.tags,
    previousItem.tags,
    nextItem.tags,
  );

  if (
    preferences === facets.preferences &&
    classifications === facets.classifications &&
    tags === facets.tags
  ) {
    return facets;
  }

  return {
    ...facets,
    preferences,
    classifications,
    tags,
  };
}

function buildMediaUrls(
  item: Pick<MediaItem, "preview_url" | "file_url" | "is_missing">,
  apiBaseUrl: string,
) {
  if (item.is_missing) {
    return { previewUrl: null, fileUrl: null };
  }
  const previewUrl = resolveApiUrl(item.preview_url, apiBaseUrl);
  const fileUrl = resolveApiUrl(item.file_url, apiBaseUrl) ?? previewUrl;
  return { previewUrl, fileUrl };
}

interface MediaCardProps {
  media: EnrichedMedia;
  onSelect: () => void;
  onDebug?: (event: string, payload?: unknown) => void;
}

function MediaCard({ media, onSelect, onDebug }: MediaCardProps) {
  const { item, previewUrl, fileUrl } = media;
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [videoPreviewRevision, setVideoPreviewRevision] = useState(0);
  const [videoPreviewRetryCount, setVideoPreviewRetryCount] = useState(0);
  const retryTimerRef = useRef<number | null>(null);
  const kindLabel = item.kind.toUpperCase();
  const classificationLabel = item.classification.replace(/_/g, " ");
  const durationLabel = formatDurationSeconds(item.duration_ms);
  const videoPreviewSrc =
    previewUrl && videoPreviewRevision > 0
      ? `${previewUrl}${previewUrl.includes("?") ? "&" : "?"}pv=${videoPreviewRevision}`
      : previewUrl;

  let previewContent: ReactNode | null = null;

  useEffect(() => {
    if (retryTimerRef.current != null) {
      window.clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
    setPreviewError(null);
    setVideoPreviewRevision(0);
    setVideoPreviewRetryCount(0);
    return () => {
      if (retryTimerRef.current != null) {
        window.clearTimeout(retryTimerRef.current);
        retryTimerRef.current = null;
      }
    };
  }, [item.id, item.kind, previewUrl]);

  useEffect(() => {
    onDebug?.("MediaCard initialised", {
      id: item.id,
      kind: item.kind,
      previewUrl,
      fileUrl,
      isMissing: item.is_missing,
    });
  }, [fileUrl, item.id, item.is_missing, item.kind, onDebug, previewUrl]);

  useEffect(() => {
    if (!previewUrl) {
      onDebug?.("MediaCard missing preview URL", {
        id: item.id,
        kind: item.kind,
        fileUrl,
        preview_path: item.preview_url,
      });
    }
  }, [fileUrl, item.id, item.kind, item.preview_url, onDebug, previewUrl]);

  useEffect(() => {
    if (!previewError) return;
    onDebug?.("MediaCard preview error", {
      id: item.id,
      kind: item.kind,
      previewUrl,
      fileUrl,
      error: previewError,
    });
  }, [fileUrl, item.id, item.kind, onDebug, previewError, previewUrl]);

  if (item.kind === "video") {
    if (videoPreviewSrc && !previewError) {
      previewContent = (
        <img
          src={videoPreviewSrc}
          alt={item.filename}
          loading="lazy"
          onLoad={(event) =>
            onDebug?.("MediaCard video preview loaded", {
              id: item.id,
              previewUrl: videoPreviewSrc,
              fileUrl,
              naturalSize: {
                width: event.currentTarget.naturalWidth,
                height: event.currentTarget.naturalHeight,
              },
            })
          }
          onError={() => {
            if (videoPreviewRetryCount >= VIDEO_PREVIEW_MAX_RETRIES) {
              setPreviewError("Video preview unavailable");
              return;
            }
            if (retryTimerRef.current != null) {
              window.clearTimeout(retryTimerRef.current);
            }
            retryTimerRef.current = window.setTimeout(() => {
              setVideoPreviewRetryCount((count) => count + 1);
              setVideoPreviewRevision((revision) => revision + 1);
            }, VIDEO_PREVIEW_RETRY_DELAY_MS);
          }}
          className="h-full w-full flex-1 object-cover transition-transform duration-200 group-hover:scale-105"
        />
      );
    } else {
      previewContent = (
        <div className="flex h-full w-full flex-1 flex-col items-center justify-center bg-neutral-950 px-4 text-center">
          <p className="rounded-full border border-neutral-700 px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.2em] text-neutral-300">
            Video
          </p>
          {durationLabel && <p className="mt-3 text-sm text-neutral-200">{durationLabel}</p>}
          {(item.width || item.height) && (
            <p className="mt-1 text-xs text-neutral-500">
              {[item.width, item.height].filter(Boolean).join(" × ")}
            </p>
          )}
          <p className="mt-3 text-[11px] text-neutral-500">
            {previewError ? "Preview unavailable" : "Generating preview..."}
          </p>
        </div>
      );
    }
  } else if (previewUrl && !previewError) {
    if (item.kind === "image" || item.kind === "gif") {
      previewContent = (
        <img
          src={previewUrl}
          alt={item.filename}
          loading="lazy"
          onLoad={(event) =>
            onDebug?.("MediaCard image loaded", {
              id: item.id,
              previewUrl,
              fileUrl,
              naturalSize: {
                width: event.currentTarget.naturalWidth,
                height: event.currentTarget.naturalHeight,
              },
            })
          }
          onError={() => setPreviewError("Image preview failed to load")}
          className="h-full w-full flex-1 object-cover transition-transform duration-200 group-hover:scale-105"
        />
      );
    }
  }

  return (
    <button
      type="button"
      onClick={onSelect}
      className={`group relative flex h-56 w-full flex-col overflow-hidden rounded-lg border bg-neutral-900/60 text-left shadow-md transition hover:border-neutral-600 hover:shadow-lg ${
        item.is_missing ? "border-rose-500/50" : "border-neutral-800"
      }`}
    >
      {item.is_missing && (
        <span className="absolute left-2 top-2 z-10 rounded bg-rose-500/80 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-rose-100">
          Missing
        </span>
      )}
      {item.redownload_requested && (
        <span className="absolute right-2 top-2 z-10 rounded bg-amber-500/80 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-50">
          Retry
        </span>
      )}
      {previewContent ?? (
        <div className="flex h-full flex-1 flex-col items-center justify-center bg-neutral-950 px-4 text-center text-xs text-neutral-400">
          <p className="font-semibold text-neutral-200">{item.filename}</p>
          <p className="mt-1 uppercase tracking-wide text-neutral-500">{kindLabel}</p>
          {previewError && <span className="mt-2 text-rose-400">{previewError}</span>}
        </div>
      )}
      <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 to-transparent p-3 text-xs leading-tight text-neutral-200">
        <p className="truncate font-medium">{item.filename}</p>
        <div className="mt-1 flex items-center justify-between text-[10px] uppercase tracking-wide text-neutral-400">
          <span>{kindLabel}</span>
          <span>{classificationLabel}</span>
        </div>
      </div>
    </button>
  );
}

interface GalleryFiltersProps {
  facets: MediaFacets | undefined;
  isLoading: boolean;
  selectedFolders: Set<string>;
  onToggleFolder: (folder: string) => void;
  selectedKinds: Set<MediaKind>;
  onToggleKind: (kind: MediaKind) => void;
  selectedPreferences: Set<MediaPreference>;
  onTogglePreference: (preference: MediaPreference) => void;
  selectedClassifications: Set<MediaClassification>;
  onToggleClassification: (classification: MediaClassification) => void;
  selectedTags: Set<string>;
  onToggleTag: (tag: string) => void;
  missingFilter: "all" | "present" | "missing";
  onMissingFilterChange: (value: "all" | "present" | "missing") => void;
  onClear: () => void;
}

function GalleryFilters({
  facets,
  isLoading,
  selectedFolders,
  onToggleFolder,
  selectedKinds,
  onToggleKind,
  selectedPreferences,
  onTogglePreference,
  selectedClassifications,
  onToggleClassification,
  selectedTags,
  onToggleTag,
  missingFilter,
  onMissingFilterChange,
  onClear,
}: GalleryFiltersProps) {
  const folderValues = facets?.folders ?? [];
  const kindValues = facets?.kinds ?? [];
  const preferenceValues = facets?.preferences ?? [];
  const classificationValues = facets?.classifications ?? [];
  const tagValues = facets?.tags ?? [];

  return (
    <div className="space-y-4 rounded-lg border border-neutral-800 bg-neutral-950/60 p-4">
      <div className="flex items-center justify-between text-xs text-neutral-400">
        <span>Filters</span>
        <button
          type="button"
          onClick={onClear}
          className="text-emerald-300 transition hover:text-emerald-200 disabled:opacity-50"
          disabled={
          selectedFolders.size === 0 &&
          selectedKinds.size === 0 &&
          selectedPreferences.size === 0 &&
          selectedClassifications.size === 0 &&
          selectedTags.size === 0 &&
          missingFilter === "all"
        }
      >
        Clear all
      </button>
    </div>

      {isLoading ? (
        <p className="text-xs text-neutral-500">Loading facets...</p>
      ) : (
        <div className="space-y-4">
          <SectionGroup title="Folders">
            {folderValues.length === 0 ? (
              <p className="text-xs text-neutral-500">No folders found yet.</p>
            ) : (
              folderValues.slice(0, 24).map((folder) => (
                <TogglePill
                  key={folder.value}
                  active={selectedFolders.has(folder.value)}
                  label={`${folder.value === "." ? "(root)" : folder.value}`}
                  count={folder.count}
                  onClick={() => onToggleFolder(folder.value)}
                />
              ))
            )}
          </SectionGroup>

          <SectionGroup title="Kinds">
            {(kindValues.length > 0 ? kindValues : DEFAULT_KIND_FACETS).map((kind) => (
              <TogglePill
                key={kind.value}
                active={selectedKinds.has(kind.value as MediaKind)}
                label={kind.value.toUpperCase()}
                count={kind.count}
                onClick={() => onToggleKind(kind.value as MediaKind)}
              />
            ))}
          </SectionGroup>

          <SectionGroup title="Preference">
            {(preferenceValues.length > 0 ? preferenceValues : DEFAULT_PREFERENCE_FACETS).map((pref) => (
              <TogglePill
                key={pref.value}
                active={selectedPreferences.has(pref.value as MediaPreference)}
                label={pref.value.toUpperCase()}
                count={pref.count}
                onClick={() => onTogglePreference(pref.value as MediaPreference)}
              />
            ))}
          </SectionGroup>

          <SectionGroup title="Classification">
            {(classificationValues.length > 0 ? classificationValues : DEFAULT_CLASSIFICATION_FACETS).map((classification) => (
              <TogglePill
                key={classification.value}
                active={selectedClassifications.has(classification.value as MediaClassification)}
                label={classification.value.replace(/_/g, " ")}
                count={classification.count}
                onClick={() => onToggleClassification(classification.value as MediaClassification)}
              />
            ))}
          </SectionGroup>

          <SectionGroup title="Tags">
            {tagValues.length === 0 ? (
              <p className="text-xs text-neutral-500">No tags discovered yet.</p>
            ) : (
              tagValues.slice(0, 32).map((tag) => (
                <TogglePill
                  key={tag.value}
                  active={selectedTags.has(tag.value)}
                  label={tag.value}
                  count={tag.count}
                  onClick={() => onToggleTag(tag.value)}
                />
              ))
            )}
          </SectionGroup>

          <SectionGroup title="Missing">
            <TogglePill
              active={missingFilter === "all"}
              label="All"
              onClick={() => onMissingFilterChange("all")}
            />
            <TogglePill
              active={missingFilter === "present"}
              label="Present"
              onClick={() => onMissingFilterChange("present")}
            />
            <TogglePill
              active={missingFilter === "missing"}
              label="Missing"
              onClick={() => onMissingFilterChange("missing")}
            />
          </SectionGroup>
        </div>
      )}
    </div>
  );
}

const DEFAULT_KIND_FACETS: FacetCount[] = [
  { value: "image", count: 0 },
  { value: "gif", count: 0 },
  { value: "video", count: 0 },
  { value: "audio", count: 0 },
];

const DEFAULT_PREFERENCE_FACETS: FacetCount[] = [
  { value: "neutral", count: 0 },
  { value: "favorite", count: 0 },
  { value: "liked", count: 0 },
  { value: "disliked", count: 0 },
];

const DEFAULT_CLASSIFICATION_FACETS: FacetCount[] = [
  { value: "unclassified", count: 0 },
  { value: "general", count: 0 },
  { value: "personal", count: 0 },
  { value: "sensitive", count: 0 },
  { value: "archive", count: 0 },
];

interface GalleryToolbarProps {
  search: string;
  onSearchChange: (value: string) => void;
  shuffleEnabled: boolean;
  onShuffleToggle: () => void;
  sortValue: string;
  onSortChange: (value: string) => void;
  page: number;
  totalPages: number;
  totalItems: number;
  hasNext: boolean;
  isFetching: boolean;
  pageSize: number;
  onPageSizeChange: (size: number) => void;
  onPageChange: (page: number) => void;
  onRefresh: () => void;
}

function GalleryToolbar({
  search,
  onSearchChange,
  shuffleEnabled,
  onShuffleToggle,
  sortValue,
  onSortChange,
  page,
  totalPages,
  totalItems,
  hasNext,
  isFetching,
  pageSize,
  onPageSizeChange,
  onPageChange,
  onRefresh,
}: GalleryToolbarProps) {
  const handlePageInput = (event: ChangeEvent<HTMLInputElement>) => {
    const value = Number(event.target.value);
    if (!Number.isNaN(value)) {
      const clamped = Math.min(Math.max(value, 1), totalPages || 1);
      onPageChange(clamped);
    }
  };

  return (
    <div className="flex flex-col gap-4 rounded-lg border border-neutral-800 bg-neutral-950/60 p-4 text-sm text-neutral-200 lg:flex-row lg:items-center lg:justify-between">
      <div className="flex flex-1 flex-wrap items-center gap-3">
        <div className="flex items-center gap-2 rounded border border-neutral-800 bg-neutral-950 px-3 py-1 text-xs text-neutral-200">
          <span className="text-neutral-500">Search</span>
          <input
            value={search}
            onChange={(event) => onSearchChange(event.target.value)}
            className="w-40 bg-transparent text-sm text-neutral-100 outline-none"
            placeholder="Filename or path"
          />
        </div>

        <button
          type="button"
          onClick={onShuffleToggle}
          className={`rounded border px-3 py-1 text-xs transition ${
            shuffleEnabled
              ? "border-emerald-400 bg-emerald-400/20 text-emerald-200"
              : "border-neutral-700 text-neutral-300 hover:border-neutral-500 hover:text-neutral-100"
          }`}
        >
          Shuffle {shuffleEnabled ? "on" : "off"}
        </button>

        <div className="flex items-center gap-2 text-xs text-neutral-400">
          <label htmlFor="gallery-sort">Sort</label>
          <select
            id="gallery-sort"
            value={sortValue}
            onChange={(event) => onSortChange(event.target.value)}
            className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-neutral-100"
          >
            {SORT_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2 text-xs text-neutral-400">
          <label htmlFor="gallery-page-size">Page size</label>
          <select
            id="gallery-page-size"
            value={pageSize}
            onChange={(event) => onPageSizeChange(Number(event.target.value))}
            className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-neutral-100"
          >
            {PAGE_SIZE_OPTIONS.map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 text-xs text-neutral-400">
        <span>
          Page {page} / {totalPages || 1}
        </span>
        <span>{totalItems} items</span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onPageChange(Math.max(page - 1, 1))}
            disabled={page <= 1 || isFetching}
            className="rounded border border-neutral-700 px-2 py-1 transition enabled:hover:border-neutral-500 enabled:hover:text-neutral-100 disabled:opacity-50"
          >
            Prev
          </button>
          <input
            type="number"
            min={1}
            value={page}
            onChange={handlePageInput}
            className="w-16 rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-center text-neutral-100 outline-none"
          />
          <button
            type="button"
            onClick={() => onPageChange(page + 1)}
            disabled={!hasNext || isFetching}
            className="rounded border border-neutral-700 px-2 py-1 transition enabled:hover:border-neutral-500 enabled:hover:text-neutral-100 disabled:opacity-50"
          >
            Next
          </button>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={isFetching}
          className="rounded border border-neutral-700 px-2 py-1 transition hover:border-neutral-500 hover:text-neutral-100 disabled:opacity-50"
        >
          {isFetching ? "Refreshing..." : "Refresh"}
        </button>
      </div>
    </div>
  );
}

interface MediaModalProps {
  items: EnrichedMedia[];
  availableTags: TagSummary[];
  tagShortcuts: TagShortcutBinding[];
  modalShortcuts: ModalShortcutBinding[];
  initialIndex: number;
  onClose: () => void;
  onNavigate: (direction: "next" | "prev") => void;
  onSetPreference: (mediaId: number, preference: MediaPreference) => void;
  onToggleTag: (mediaId: number, tagName: string) => void;
  onSetRedownload: (mediaId: number, requested: boolean, reason?: string) => void;
  onToggleShuffle: () => void;
  isPreferenceUpdating: boolean;
  isTagUpdating: boolean;
  isRedownloadUpdating: boolean;
  onDebug?: (event: string, payload?: unknown) => void;
}

function MediaModal({
  items,
  availableTags,
  tagShortcuts,
  modalShortcuts,
  initialIndex,
  onClose,
  onNavigate,
  onSetPreference,
  onToggleTag,
  onSetRedownload,
  onToggleShuffle,
  isPreferenceUpdating,
  isTagUpdating,
  isRedownloadUpdating,
  onDebug,
}: MediaModalProps) {
  const [currentIndex, setCurrentIndex] = useState(initialIndex);
  const currentIndexRef = useRef(initialIndex);
  const [autoAdvance, setAutoAdvance] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    return window.localStorage.getItem(MODAL_AUTO_ADVANCE_KEY) === "true";
  });
  const [autoAdvanceDelay, setAutoAdvanceDelay] = useState<number>(() => {
    if (typeof window === "undefined") return DEFAULT_AUTO_ADVANCE_DELAY_MS;
    const stored = Number(window.localStorage.getItem(MODAL_DELAY_KEY));
    return Number.isFinite(stored) && stored > 0 ? stored : DEFAULT_AUTO_ADVANCE_DELAY_MS;
  });
  const [volume, setVolume] = useState<number>(() => {
    if (typeof window === "undefined") return 1;
    const stored = Number(window.localStorage.getItem(MODAL_VOLUME_KEY));
    if (Number.isFinite(stored) && stored >= 0 && stored <= 1) {
      return stored;
    }
    return 1;
  });
  const [muted, setMuted] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    return window.localStorage.getItem(MODAL_MUTED_KEY) === "true";
  });
  const mediaRef = useRef<HTMLMediaElement | null>(null);
  const timerRef = useRef<number | undefined>();
  const modalRef = useRef<HTMLDivElement | null>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const fullscreenSupported =
    typeof document !== "undefined" &&
    Boolean(document.fullscreenEnabled ?? document.exitFullscreen);
  const favoritePreference: MediaPreference = "favorite";
  const likedPreference: MediaPreference = "liked";
  const dislikedPreference: MediaPreference = "disliked";
  const neutralPreference: MediaPreference = "neutral";
  const [mediaError, setMediaError] = useState<string | null>(null);
  const [tagDraft, setTagDraft] = useState("");
  const [redownloadReason, setRedownloadReason] = useState("");

  useEffect(() => {
    currentIndexRef.current = initialIndex;
    setCurrentIndex(initialIndex);
  }, [initialIndex]);

  useEffect(() => {
    currentIndexRef.current = currentIndex;
  }, [currentIndex]);

  useEffect(() => {
    if (currentIndexRef.current > items.length - 1) {
      const clampedIndex = Math.max(0, items.length - 1);
      currentIndexRef.current = clampedIndex;
      setCurrentIndex(clampedIndex);
    }
  }, [items.length]);

  const current = items[currentIndex];
  const item = current?.item;
  const previewUrl = current?.previewUrl ?? null;
  const mediaFileUrl = current?.fileUrl ?? current?.previewUrl ?? null;
  const preference = current?.preference ?? item?.preference ?? neutralPreference;
  const preferenceLabel =
    preference.slice(0, 1).toUpperCase() + preference.slice(1).replace(/_/g, " ");
  const hasNext = currentIndex < items.length - 1;
  const hasPrev = currentIndex > 0;
  const currentTags = useMemo(() => item?.tags ?? [], [item?.tags]);
  const sortedShortcutBindings = useMemo(
    () => [...tagShortcuts].sort((left, right) => left.key.localeCompare(right.key)),
    [tagShortcuts],
  );
  const modalShortcutBindings = useMemo(
    () => new Map(modalShortcuts.map((binding) => [binding.key, binding])),
    [modalShortcuts],
  );

  useEffect(() => {
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = "";
    };
  }, []);

  const navigate = useCallback(
    (direction: "next" | "prev") => {
      const idx = currentIndexRef.current;
      let target = idx;

      if (direction === "next" && idx < items.length - 1) {
        target = idx + 1;
      } else if (direction === "prev" && idx > 0) {
        target = idx - 1;
      }

      if (target === idx) {
        onDebug?.("MediaModal navigate boundary", {
          direction,
          index: idx,
          total: items.length,
        });
        return;
      }

      currentIndexRef.current = target;
      setCurrentIndex(target);

      onDebug?.("MediaModal navigate request", {
        direction,
        from: idx,
        to: target,
        total: items.length,
      });
      onNavigate(direction);
    },
    [items.length, onDebug, onNavigate],
  );

  const toggleFullscreen = useCallback(async () => {
    if (!fullscreenSupported || typeof document === "undefined") return;
    const target = modalRef.current;
    if (!target) return;

    try {
      if (document.fullscreenElement === target) {
        if (typeof document.exitFullscreen === "function") {
          await document.exitFullscreen();
        }
      } else if (typeof target.requestFullscreen === "function") {
        await target.requestFullscreen();
      }
    } catch (error) {
      onDebug?.("MediaModal fullscreen toggle failed", {
        error:
          error instanceof Error
            ? { name: error.name, message: error.message, stack: error.stack }
            : String(error),
      });
    }
  }, [fullscreenSupported, onDebug]);

  const seekBySeconds = useCallback((deltaSeconds: number) => {
    const node = mediaRef.current;
    if (!node) return;
    const duration = node.duration;
    if (!Number.isFinite(duration) || duration <= 0) return;
    const nextTime = Math.min(Math.max(node.currentTime + deltaSeconds, 0), duration);
    if (Number.isFinite(nextTime)) {
      node.currentTime = nextTime;
    }
  }, []);

  const seekByVideoPercent = useCallback(
    (percent: number) => {
      if (item?.kind !== "video") return;
      const node = mediaRef.current;
      if (!node) return;
      const duration = node.duration;
      if (!Number.isFinite(duration) || duration <= 0) return;
      const delta = duration * percent;
      const nextTime = Math.min(Math.max(node.currentTime + delta, 0), duration);
      if (Number.isFinite(nextTime)) {
        node.currentTime = nextTime;
      }
    },
    [item?.kind],
  );

  const seekByRemainingVideoPercent = useCallback(
    (percent: number) => {
      if (item?.kind !== "video") return;
      const node = mediaRef.current;
      if (!node) return;
      const duration = node.duration;
      if (!Number.isFinite(duration) || duration <= 0) return;
      const remaining = Math.max(duration - node.currentTime, 0);
      const nextTime = Math.min(Math.max(node.currentTime + remaining * percent, 0), duration);
      if (Number.isFinite(nextTime)) {
        node.currentTime = nextTime;
      }
    },
    [item?.kind],
  );

  const executeModalShortcut = useCallback(
    (binding: ModalShortcutBinding) => {
      switch (binding.action) {
        case "navigate_next":
          navigate("next");
          return;
        case "navigate_prev":
          navigate("prev");
          return;
        case "toggle_shuffle":
          onToggleShuffle();
          return;
        case "toggle_mute":
          setMuted((value) => !value);
          return;
        case "toggle_auto_advance":
          setAutoAdvance((value) => !value);
          return;
        case "toggle_fullscreen":
          void toggleFullscreen();
          return;
        case "set_preference_liked":
          if (item) {
            onSetPreference(item.id, likedPreference);
          }
          return;
        case "set_preference_favorite":
          if (item) {
            onSetPreference(item.id, favoritePreference);
          }
          return;
        case "set_preference_disliked":
          if (item) {
            onSetPreference(item.id, dislikedPreference);
          }
          return;
        case "seek_seconds":
          seekBySeconds(binding.amount ?? 0);
          return;
        case "seek_total_percent":
          seekByVideoPercent((binding.amount ?? 0) / 100);
          return;
        case "seek_remaining_percent":
          seekByRemainingVideoPercent((binding.amount ?? 0) / 100);
          return;
      }
    },
    [
      dislikedPreference,
      favoritePreference,
      item,
      likedPreference,
      navigate,
      onSetPreference,
      onToggleShuffle,
      seekByRemainingVideoPercent,
      seekBySeconds,
      seekByVideoPercent,
      toggleFullscreen,
    ],
  );

  useEffect(() => {
    if (typeof document === "undefined") return;

    const handleFullscreenChange = () => {
      const target = modalRef.current;
      const active = Boolean(target && document.fullscreenElement === target);
      setIsFullscreen(active);
      if (active) {
        onDebug?.("MediaModal fullscreen entered", { id: item?.id });
      } else if (document.fullscreenElement == null) {
        onDebug?.("MediaModal fullscreen exited", { id: item?.id });
      }
    };

    document.addEventListener("fullscreenchange", handleFullscreenChange);
    handleFullscreenChange();

    return () => {
      document.removeEventListener("fullscreenchange", handleFullscreenChange);
    };
  }, [item?.id, onDebug]);

  useEffect(() => {
    return () => {
      if (
        typeof document !== "undefined" &&
        document.fullscreenElement === modalRef.current &&
        typeof document.exitFullscreen === "function"
      ) {
        document
          .exitFullscreen()
          .catch(() => {
            /* ignore fullscreen exit errors on cleanup */
          });
      }
    };
  }, []);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      const target = event.target;
      if (
        target instanceof HTMLInputElement ||
        target instanceof HTMLTextAreaElement ||
        target instanceof HTMLSelectElement
      ) {
        return;
      }

      const key = event.key;
      const lower = key.toLowerCase();

      if (key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }

      if (key === "ArrowRight") {
        event.preventDefault();
        navigate("next");
        return;
      }

      if (key === "ArrowLeft") {
        event.preventDefault();
        navigate("prev");
        return;
      }

      if (key === "ArrowUp" && item) {
        event.preventDefault();
        onSetPreference(item.id, likedPreference);
        return;
      }

      if (key === "ArrowDown" && item) {
        event.preventDefault();
        onSetPreference(item.id, dislikedPreference);
        return;
      }

      if (event.shiftKey && lower === "f") {
        event.preventDefault();
        toggleFullscreen();
        return;
      }

      if (event.code === "Space") {
        event.preventDefault();
        setAutoAdvance((value) => !value);
        return;
      }

      const modalBinding = modalShortcutBindings.get(lower);
      if (modalBinding) {
        event.preventDefault();
        executeModalShortcut(modalBinding);
        return;
      }

      if (item) {
        const binding = tagShortcuts.find((entry) => entry.key === lower);
        if (binding) {
          event.preventDefault();
          onToggleTag(item.id, binding.tag_name);
        }
      }
    };

    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [
    dislikedPreference,
    favoritePreference,
    item,
    likedPreference,
    navigate,
    onClose,
    executeModalShortcut,
    modalShortcutBindings,
    onToggleTag,
    tagShortcuts,
    toggleFullscreen,
  ]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(MODAL_VOLUME_KEY, String(volume));
  }, [volume]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(MODAL_MUTED_KEY, muted ? "true" : "false");
  }, [muted]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(MODAL_DELAY_KEY, String(autoAdvanceDelay));
  }, [autoAdvanceDelay]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(MODAL_AUTO_ADVANCE_KEY, autoAdvance ? "true" : "false");
  }, [autoAdvance]);

  useEffect(() => {
    const loaders: Array<HTMLImageElement | HTMLVideoElement | HTMLAudioElement> = [];
    const preloadTimer = window.setTimeout(() => {
      const indices = [currentIndex + 1, currentIndex - 1];
      indices.forEach((idx) => {
        if (idx < 0 || idx >= items.length) return;
        const neighbour = items[idx];
        const url = neighbour.fileUrl ?? neighbour.previewUrl;
        if (!url) return;
        if (neighbour.item.kind === "image" || neighbour.item.kind === "gif") {
          const img = new Image();
          img.src = url;
          loaders.push(img as HTMLImageElement);
        } else if (neighbour.item.kind === "video") {
          const video = document.createElement("video");
          video.preload = "metadata";
          video.src = url;
          video.muted = true;
          video.load();
          loaders.push(video);
        } else if (neighbour.item.kind === "audio") {
          const audio = document.createElement("audio");
          audio.preload = "metadata";
          audio.src = url;
          audio.load();
          loaders.push(audio);
        }
      });
    }, MODAL_NEIGHBOR_PRELOAD_DELAY_MS);
    return () => {
      window.clearTimeout(preloadTimer);
      loaders.forEach((loader) => {
        try {
          loader.src = "";
        } catch {
          /* ignore */
        }
      });
    };
  }, [currentIndex, items]);

  useEffect(() => {
    if (timerRef.current) {
      window.clearTimeout(timerRef.current);
      timerRef.current = undefined;
    }

    if (!autoAdvance) return;
    if (!item) return;

    const mediaType = item.kind;
    if ((mediaType === "image" || mediaType === "gif") && hasNext) {
      timerRef.current = window.setTimeout(() => {
        navigate("next");
      }, autoAdvanceDelay);
    } else if (mediaType === "image" || mediaType === "gif") {
      setAutoAdvance(false);
    }

    return () => {
      if (timerRef.current) {
        window.clearTimeout(timerRef.current);
        timerRef.current = undefined;
      }
    };
  }, [autoAdvance, autoAdvanceDelay, hasNext, item, navigate]);

  useEffect(() => {
    const node = mediaRef.current;
    if (!node) return;
    node.volume = volume;
    node.muted = muted;
    if (item?.kind === "video" || item?.kind === "audio") {
      const playPromise = node.play();
      if (playPromise && typeof playPromise.catch === "function") {
        playPromise.catch(() => {
          /* ignore autoplay rejections */
          onDebug?.("MediaModal autoplay blocked", {
            id: item?.id,
            kind: item?.kind,
          });
        });
      }
    }
  }, [item, muted, onDebug, volume]);

  useEffect(() => {
    setMediaError(null);
  }, [currentIndex]);

  useEffect(() => {
    setTagDraft("");
    setRedownloadReason(item?.redownload_reason ?? "");
  }, [item?.id, item?.redownload_reason]);

  useEffect(() => {
    onDebug?.("MediaModal current item", {
      index: currentIndex,
      id: item?.id,
      kind: item?.kind,
      mediaFileUrl,
      previewUrl,
    });
  }, [currentIndex, item?.id, item?.kind, mediaFileUrl, onDebug, previewUrl]);

  useEffect(() => {
    if (!mediaError) return;
    onDebug?.("MediaModal media error", {
      index: currentIndex,
      id: item?.id,
      mediaFileUrl,
      previewUrl,
      error: mediaError,
    });
  }, [currentIndex, item?.id, mediaError, mediaFileUrl, onDebug, previewUrl]);

  if (!item) return null;

  const isVideo = item.kind === "video" && Boolean(mediaFileUrl);
  const isAudio = item.kind === "audio" && Boolean(mediaFileUrl);
  const showDetailPanels = !isFullscreen;
  const mediaColumnClass = isFullscreen
    ? "flex flex-1 min-h-0 flex-col gap-4"
    : "flex flex-col gap-4 overflow-auto";
  const mediaWrapperClass = isFullscreen
    ? "flex flex-1 min-h-0 w-full items-center justify-center"
    : "flex items-center justify-center";
  const videoSizingClass = isFullscreen
    ? "h-full w-full object-contain"
    : "max-h-[70vh] w-full rounded-lg";
  const imageSizingClass = isFullscreen
    ? "h-full w-full object-contain"
    : "max-h-[70vh] w-auto rounded-lg object-contain";
  const controlSectionClass = `${
    isFullscreen
      ? "mt-auto rounded-lg border border-neutral-800/60 bg-neutral-950/80 p-4 backdrop-blur-sm"
      : "mt-2"
  } flex flex-col gap-3 text-xs text-neutral-400 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between`;

  const mediaContent = (() => {
    if (isVideo && mediaFileUrl) {
      return (
        <video
          ref={(element) => {
            mediaRef.current = element;
          }}
          src={mediaFileUrl}
          poster={previewUrl ?? undefined}
          controls
          autoPlay
          onEnded={() => {
            if (autoAdvance) {
              navigate("next");
            }
          }}
          onError={() => setMediaError("Video failed to load")}
          className={videoSizingClass}
        />
      );
    }
    if (isAudio && mediaFileUrl) {
      return (
        <div className="flex w-full flex-col items-center gap-4">
          {previewUrl && (
            <img src={previewUrl} alt={item.filename} className="h-48 w-48 rounded-full object-cover" />
          )}
          <audio
            ref={(element) => {
              mediaRef.current = element;
            }}
            controls
            autoPlay
            className="w-full"
            onEnded={() => {
              if (autoAdvance) {
                navigate("next");
              }
            }}
            onError={() => setMediaError("Audio failed to load")}
          >
            <source src={mediaFileUrl} />
          </audio>
        </div>
      );
    }
    mediaRef.current = null;
    if (previewUrl) {
      return (
        <img
          src={previewUrl}
          alt={item.filename}
          className={imageSizingClass}
          onError={() => setMediaError("Image failed to load")}
        />
      );
    }
    return (
      <div className="rounded border border-neutral-700 bg-neutral-900 px-6 py-8 text-center text-sm text-neutral-300">
        <p>No preview available.</p>
      </div>
    );
  })();

  return (
    <div
      ref={modalRef}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-6"
    >
      <div
        className={`relative flex w-full flex-col gap-4 overflow-hidden rounded-lg border border-neutral-700 bg-neutral-950 p-6 ${
          isFullscreen ? "h-full max-h-none max-w-none" : "max-h-[90vh] max-w-5xl"
        }`}
      >
        <button
          type="button"
          onClick={onClose}
          className="absolute right-4 top-4 text-sm text-neutral-400 transition hover:text-neutral-100"
        >
          Close
        </button>
        <div className={mediaColumnClass}>
          {showDetailPanels && (
            <div className="flex items-center justify-between text-sm text-neutral-400">
              <span className="font-medium text-neutral-100">{item.filename}</span>
              <div className="flex gap-3 text-xs uppercase tracking-wide">
                <span>{item.kind}</span>
                <span>{item.classification}</span>
                <span>{preferenceLabel}</span>
              </div>
            </div>
          )}
          <div className={mediaWrapperClass}>{mediaContent}</div>
          {mediaError && (
            <div className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
              {mediaError}
            </div>
          )}
          {showDetailPanels && (
            <div className="grid gap-2 text-xs text-neutral-400 md:grid-cols-2">
              <span>Path: {item.path}</span>
              <span>Library: {item.library_id}</span>
              {item.relative_dir && <span>Folder: {item.relative_dir}</span>}
              {item.size_bytes && <span>Size: {(item.size_bytes / (1024 * 1024)).toFixed(2)} MB</span>}
              {item.duration_ms && <span>Duration: {(item.duration_ms / 1000).toFixed(1)} s</span>}
              {item.width && item.height && <span>Resolution: {item.width}×{item.height}</span>}
            </div>
          )}
          {showDetailPanels && (
            <div className="space-y-3 rounded-lg border border-neutral-800 bg-neutral-950/40 p-3 text-xs text-neutral-300">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-neutral-100">Tags</span>
                {sortedShortcutBindings.length > 0 && (
                  <span className="text-neutral-500">
                    Shortcuts: {sortedShortcutBindings.map((entry) => `${entry.key.toUpperCase()}=${entry.tag_name}`).join(", ")}
                  </span>
                )}
              </div>
              {currentTags.length > 0 ? (
                <div className="flex flex-wrap gap-2">
                  {currentTags.map((tag) => (
                    <button
                      key={`current-tag-${tag}`}
                      type="button"
                      onClick={() => onToggleTag(item.id, tag)}
                      disabled={isTagUpdating}
                      className="rounded-full border border-emerald-500/50 bg-emerald-500/10 px-3 py-1 text-[11px] text-emerald-100 transition hover:border-emerald-400 disabled:opacity-50"
                    >
                      {tag} ×
                    </button>
                  ))}
                </div>
              ) : (
                <p className="text-neutral-500">No tags on this item yet.</p>
              )}
              <div className="flex flex-wrap gap-2">
                {availableTags.map((tag) => {
                  const active = currentTags.includes(tag.name);
                  return (
                    <button
                      key={`available-tag-${tag.id}`}
                      type="button"
                      onClick={() => onToggleTag(item.id, tag.name)}
                      disabled={isTagUpdating}
                      className={`rounded-full border px-3 py-1 text-[11px] transition ${
                        active
                          ? "border-emerald-400 bg-emerald-500/20 text-emerald-100"
                          : "border-neutral-700 text-neutral-300 hover:border-neutral-500 hover:text-neutral-100"
                      } disabled:opacity-50`}
                    >
                      {tag.name}
                    </button>
                  );
                })}
              </div>
              <div className="flex flex-wrap items-end gap-2">
                <label className="flex min-w-[220px] flex-1 flex-col text-xs text-neutral-300">
                  Quick tag toggle
                  <input
                    value={tagDraft}
                    onChange={(event) => setTagDraft(event.target.value)}
                    list="gallery-tag-options"
                    className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-100 focus:border-neutral-500 focus:outline-none"
                    placeholder="Type an existing or new tag"
                  />
                </label>
                <button
                  type="button"
                  onClick={() => {
                    const value = tagDraft.trim();
                    if (!value) return;
                    onToggleTag(item.id, value);
                    setTagDraft("");
                  }}
                  disabled={!tagDraft.trim() || isTagUpdating}
                  className="rounded border border-sky-600/60 px-3 py-2 text-xs text-sky-100 transition hover:border-sky-500 hover:text-white disabled:opacity-50"
                >
                  Toggle tag
                </button>
                <datalist id="gallery-tag-options">
                  {availableTags.map((tag) => (
                    <option key={`option-${tag.id}`} value={tag.name} />
                  ))}
                </datalist>
              </div>
            </div>
          )}
        </div>
        <div className={controlSectionClass}>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => navigate("prev")}
              disabled={!hasPrev}
              className="rounded border border-neutral-700 px-3 py-1 transition enabled:hover:border-neutral-500 enabled:hover:text-neutral-100 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              onClick={() => navigate("next")}
              disabled={!hasNext}
              className="rounded border border-neutral-700 px-3 py-1 transition enabled:hover:border-neutral-500 enabled:hover:text-neutral-100 disabled:opacity-40"
            >
              Next
            </button>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={toggleFullscreen}
              disabled={!fullscreenSupported}
              aria-pressed={isFullscreen}
              title="Toggle fullscreen (Shift+F)"
              className={`rounded border px-3 py-1 transition ${
                isFullscreen
                  ? "border-sky-400 bg-sky-500/20 text-sky-100"
                  : "border-neutral-700 text-neutral-200 hover:border-sky-400 hover:text-sky-100"
              } disabled:opacity-40 disabled:cursor-not-allowed`}
            >
              {isFullscreen ? "Exit fullscreen" : "Enter fullscreen"}
            </button>
            <span className="text-[10px] uppercase tracking-wide text-neutral-500">Shift+F</span>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={autoAdvance}
                onChange={(event) => setAutoAdvance(event.target.checked)}
                className="h-4 w-4 rounded border-neutral-600 bg-neutral-900 text-emerald-400 focus:ring-emerald-500"
              />
              <span className="text-neutral-300">Auto advance</span>
            </label>
            {autoAdvance && (
              <select
                value={autoAdvanceDelay}
                onChange={(event) => setAutoAdvanceDelay(Number(event.target.value))}
                className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-neutral-100"
              >
                {AUTO_ADVANCE_OPTIONS_MS.map((option) => (
                  <option key={option} value={option}>
                    {Math.round(option / 1000)}s
                  </option>
                ))}
              </select>

            )}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => setMuted((value) => !value)}
              className="rounded border border-neutral-700 px-3 py-1 transition hover:border-neutral-500 hover:text-neutral-100"
            >
              {muted ? "Unmute" : "Mute"}
            </button>
            <div className="flex items-center gap-2">
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={muted ? 0 : volume}
                onChange={(event) => {
                  const nextVolume = Number(event.target.value);
                  setVolume(nextVolume);
                  if (nextVolume > 0 && muted) {
                    setMuted(false);
                  }
                }}
                className="w-24"
              />
              <span>{Math.round(volume * 100)}%</span>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-neutral-300">Preference:</span>
        <button
          type="button"
          onClick={() =>
            onSetPreference(
              item.id,
              preference === favoritePreference ? neutralPreference : favoritePreference,
            )
          }
          disabled={isPreferenceUpdating}
          className={`rounded border px-3 py-1 transition ${
            preference === favoritePreference
              ? "border-amber-400 bg-amber-500/30 text-amber-100"
              : "border-neutral-700 text-neutral-200 hover:border-amber-400 hover:text-amber-100"
          } ${isPreferenceUpdating ? "opacity-60" : ""}`}
        >
          {preference === favoritePreference ? "Favorited" : "Favorite"}
        </button>
        <button
          type="button"
          onClick={() =>
            onSetPreference(item.id, preference === likedPreference ? neutralPreference : likedPreference)
          }
          disabled={isPreferenceUpdating}
          className={`rounded border px-3 py-1 transition ${
            preference === likedPreference
              ? "border-emerald-400 bg-emerald-500/30 text-emerald-100"
              : "border-neutral-700 text-neutral-200 hover:border-emerald-400 hover:text-emerald-100"
          } ${isPreferenceUpdating ? "opacity-60" : ""}`}
        >
          {preference === likedPreference ? "Liked" : "Like"}
        </button>
        <button
          type="button"
          onClick={() =>
            onSetPreference(
              item.id,
              preference === dislikedPreference ? neutralPreference : dislikedPreference,
            )
          }
          disabled={isPreferenceUpdating}
          className={`rounded border px-3 py-1 transition ${
            preference === dislikedPreference
              ? "border-rose-400 bg-rose-500/30 text-rose-100"
              : "border-neutral-700 text-neutral-200 hover:border-rose-400 hover:text-rose-100"
          } ${isPreferenceUpdating ? "opacity-60" : ""}`}
        >
          {preference === dislikedPreference ? "Disliked" : "Dislike"}
        </button>
        <button
          type="button"
          onClick={() => onSetPreference(item.id, neutralPreference)}
          disabled={isPreferenceUpdating}
          className={`rounded border border-neutral-700 px-3 py-1 transition hover:border-neutral-500 hover:text-neutral-100 ${
            isPreferenceUpdating ? "opacity-60" : ""
          }`}
        >
          Neutral
        </button>
      </div>
          <div className="flex flex-wrap items-end gap-3">
            <label className="flex min-w-[240px] flex-1 flex-col text-xs text-neutral-300">
              Re-download reason
              <input
                value={redownloadReason}
                onChange={(event) => setRedownloadReason(event.target.value)}
                className="mt-1 rounded border border-neutral-700 bg-neutral-950 px-3 py-2 text-sm text-neutral-100 focus:border-neutral-500 focus:outline-none"
                placeholder="Why should this be retried?"
              />
            </label>
            <button
              type="button"
              onClick={() =>
                onSetRedownload(
                  item.id,
                  !item.redownload_requested,
                  redownloadReason.trim(),
                )
              }
              disabled={isRedownloadUpdating}
              className={`rounded border px-3 py-2 text-xs transition ${
                item.redownload_requested
                  ? "border-amber-400 bg-amber-500/20 text-amber-100"
                  : "border-neutral-700 text-neutral-200 hover:border-amber-400 hover:text-amber-100"
              } ${isRedownloadUpdating ? "opacity-60" : ""}`}
            >
              {item.redownload_requested ? "Clear re-download flag" : "Flag for re-download"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

interface GallerySectionProps {
  libraries: Library[];
  tagShortcuts: TagShortcutBinding[];
  modalShortcuts: ModalShortcutBinding[];
}

export function GallerySection({ libraries, tagShortcuts, modalShortcuts }: GallerySectionProps) {
  const queryClient = useQueryClient();
  const apiBaseUrl = API_BASE_URL;

  const [libraryFilter, setLibraryFilter] = useState<number | "all">("all");
  const [trashSummary, setTrashSummary] = useState<TrashDislikedSummary | null>(null);
  const [selectedFolders, setSelectedFolders] = useState<Set<string>>(new Set());
  const [selectedKinds, setSelectedKinds] = useState<Set<MediaKind>>(new Set());
  const [selectedPreferences, setSelectedPreferences] = useState<Set<MediaPreference>>(new Set());
  const [selectedClassifications, setSelectedClassifications] = useState<Set<MediaClassification>>(new Set());
  const [selectedTags, setSelectedTags] = useState<Set<string>>(new Set());
  const [missingFilter, setMissingFilter] = useState<"all" | "present" | "missing">("all");
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search, 300);

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const [sortBy, setSortBy] = useState<MediaListParams["sort_by"]>("created_at");
  const [sortDirection, setSortDirection] = useState<MediaListParams["sort_direction"]>("desc");

  const [shuffleEnabled, setShuffleEnabled] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    return window.localStorage.getItem(SHUFFLE_ENABLED_KEY) === "true";
  });
  const [shuffleSeed, setShuffleSeed] = useState<number | null>(() => {
    if (typeof window === "undefined") return null;
    const stored = window.localStorage.getItem(SHUFFLE_SEED_KEY);
    if (!stored) return null;
    const parsed = Number(stored);
    return Number.isFinite(parsed) ? parsed : null;
  });

  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(SHUFFLE_ENABLED_KEY, shuffleEnabled ? "true" : "false");
  }, [shuffleEnabled]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    if (shuffleSeed != null) {
      window.localStorage.setItem(SHUFFLE_SEED_KEY, String(shuffleSeed));
    } else {
      window.localStorage.removeItem(SHUFFLE_SEED_KEY);
    }
  }, [shuffleSeed]);

  const libraryIdParam = libraryFilter === "all" ? undefined : libraryFilter;
  useEffect(() => {
    setTrashSummary(null);
  }, [libraryFilter]);

  const trashStatusMessage = useMemo(() => {
    if (!trashSummary) return null;
    const skippedTotal =
      trashSummary.skipped_missing +
      trashSummary.skipped_outside_library +
      trashSummary.skipped_already_trashed;
    const removedMissing = trashSummary.removed_missing ?? 0;
    const remainingSkipped = Math.max(skippedTotal - removedMissing, 0);
    const parts: string[] = [];
    parts.push(`Moved ${trashSummary.moved} file${trashSummary.moved === 1 ? "" : "s"} to trash`);
    if (removedMissing > 0) {
      parts.push(
        `removed ${removedMissing} missing item${removedMissing === 1 ? "" : "s"} from the library`,
      );
    }
    if (remainingSkipped > 0) {
      parts.push(`skipped ${remainingSkipped}`);
    }
    if (trashSummary.failed > 0) {
      parts.push(`failed ${trashSummary.failed}`);
    }
    return parts.join("; ");
  }, [trashSummary]);

  const folderFilters = useMemo(() => Array.from(selectedFolders).sort(), [selectedFolders]);
  const kindFilters = useMemo(() => Array.from(selectedKinds).sort(), [selectedKinds]);
  const preferenceFilters = useMemo(
    () => Array.from(selectedPreferences).sort(),
    [selectedPreferences],
  );
  const classificationFilters = useMemo(
    () => Array.from(selectedClassifications).sort(),
    [selectedClassifications],
  );
  const tagFilters = useMemo(() => Array.from(selectedTags).sort(), [selectedTags]);

  const queryParams = useMemo(() => {
    const params: Record<string, unknown> = {
      page,
      page_size: pageSize,
      sort_by: sortBy,
      sort_direction: sortDirection,
    };
    if (libraryIdParam != null) params.library_id = libraryIdParam;
    if (folderFilters.length) params.folders = folderFilters;
    if (kindFilters.length) params.kinds = kindFilters;
    if (preferenceFilters.length) params.preferences = preferenceFilters;
    if (classificationFilters.length) params.classifications = classificationFilters;
    if (tagFilters.length) params.tags = tagFilters;
    if (missingFilter === "missing") params.is_missing = true;
    if (missingFilter === "present") params.is_missing = false;
    if (debouncedSearch.trim()) params.search = debouncedSearch.trim();
    if (shuffleEnabled) {
      params.shuffle = true;
      if (shuffleSeed != null) params.shuffle_seed = shuffleSeed;
    }
    return params;
  }, [
    page,
    pageSize,
    libraryIdParam,
    folderFilters,
    kindFilters,
    preferenceFilters,
    classificationFilters,
    tagFilters,
    missingFilter,
    debouncedSearch,
    sortBy,
    sortDirection,
    shuffleEnabled,
    shuffleSeed,
  ]);

  const rerollFilters = useMemo<ShuffleRerollRequest>(() => {
    const params: ShuffleRerollRequest = {};
    if (libraryIdParam != null) params.library_id = libraryIdParam;
    if (folderFilters.length) params.folders = folderFilters;
    if (kindFilters.length) params.kinds = kindFilters;
    if (preferenceFilters.length) params.preferences = preferenceFilters;
    if (classificationFilters.length) params.classifications = classificationFilters;
    if (tagFilters.length) params.tags = tagFilters;
    if (debouncedSearch.trim()) params.search = debouncedSearch.trim();
    return params;
  }, [
    libraryIdParam,
    folderFilters,
    kindFilters,
    preferenceFilters,
    classificationFilters,
    tagFilters,
    debouncedSearch,
  ]);

  const queryKey = useMemo(() => ["media", "gallery", queryParams], [queryParams]);

  const mediaQuery = useQuery({
    queryKey,
    queryFn: () => fetchMedia(queryParams),
    keepPreviousData: true,
  });
  const tagsQuery = useQuery({
    queryKey: ["tags"],
    queryFn: () => fetchTags(),
    staleTime: FACETS_STALE_TIME_MS,
  });

  const mediaPage = mediaQuery.data;
  const mediaItems = useMemo(() => mediaPage?.items ?? [], [mediaPage]);
  const [pendingPreferenceIds, setPendingPreferenceIds] = useState<Set<number>>(new Set());
  const [pendingTagIds, setPendingTagIds] = useState<Set<number>>(new Set());
  const [pendingRedownloadIds, setPendingRedownloadIds] = useState<Set<number>>(new Set());
  const debugEnabled = useMemo(() => isGalleryDebugEnabled(), []);
  const [debugMessages, setDebugMessages] = useState<string[]>([]);

  const logDebug = useCallback(
    (event: string, payload?: unknown) => {
      if (!debugEnabled) return;
      const timestamp = new Date().toISOString();
      const replacer = (_key: string, value: unknown) => {
        if (value instanceof Set) {
          return Array.from(value);
        }
        if (value instanceof Map) {
          return Object.fromEntries(value as Map<unknown, unknown>);
        }
        if (value instanceof Error) {
          return {
            name: value.name,
            message: value.message,
            stack: value.stack,
          };
        }
        return value;
      };
      let serialised: string | undefined;
      if (payload !== undefined) {
        try {
          serialised = JSON.stringify(payload, replacer, 2);
        } catch {
          serialised = String(payload);
        }
      }
      console.debug(`[Gallery] ${event}`, payload ?? "");
      const entry = serialised ? `${timestamp} • ${event}\n${serialised}` : `${timestamp} • ${event}`;
      setDebugMessages((previous) => {
        const next = [...previous, entry];
        return next.length > 50 ? next.slice(next.length - 50) : next;
      });
    },
    [debugEnabled],
  );

  const clearDebug = useCallback(() => {
    if (!debugEnabled) return;
    setDebugMessages([]);
  }, [debugEnabled]);

  useEffect(() => {
    logDebug("GallerySection context", { apiBaseUrl });
  }, [apiBaseUrl, logDebug]);

  useEffect(() => {
    logDebug("Gallery query params", queryParams);
  }, [logDebug, queryParams]);

  const enrichedItems = useMemo(
    () =>
      mediaItems.map((item) => {
        const urls = buildMediaUrls(item, apiBaseUrl);
        const preference = item.preference;
        return { item: { ...item, preference }, ...urls, preference } satisfies EnrichedMedia;
      }),
    [mediaItems, apiBaseUrl],
  );

  useEffect(() => {
    logDebug("Media query state", {
      status: mediaQuery.status,
      isFetching: mediaQuery.isFetching,
      isLoading: mediaQuery.isLoading,
      resultCount: mediaItems.length,
    });
  }, [logDebug, mediaItems.length, mediaQuery.isFetching, mediaQuery.isLoading, mediaQuery.status]);

  useEffect(() => {
    if (!mediaQuery.error) return;
    const error = mediaQuery.error;
    logDebug("Media query error", error instanceof Error
      ? { name: error.name, message: error.message, stack: error.stack }
      : { error: String(error) });
  }, [logDebug, mediaQuery.error]);

  useEffect(() => {
    if (!enrichedItems.length) {
      logDebug("Enriched items empty", { params: queryParams });
      return;
    }
    logDebug("Enriched items sample", {
      count: enrichedItems.length,
      sample: enrichedItems.slice(0, Math.min(3, enrichedItems.length)).map((entry) => ({
        id: entry.item.id,
        kind: entry.item.kind,
        previewUrl: entry.previewUrl,
        fileUrl: entry.fileUrl,
        isMissing: entry.item.is_missing,
      })),
    });
  }, [enrichedItems, logDebug, queryParams]);

  useEffect(() => {
    if (!mediaPage?.shuffle_seed) return;
    if (shuffleEnabled && mediaPage.shuffle_seed !== shuffleSeed) {
      setShuffleSeed(mediaPage.shuffle_seed);
    }
  }, [mediaPage?.shuffle_seed, shuffleEnabled, shuffleSeed]);

  useEffect(() => {
    if (!mediaPage?.has_next) return;
    const nextParams = { ...queryParams, page: page + 1 };
    if (shuffleEnabled && mediaPage.shuffle_seed != null) {
      nextParams.shuffle_seed = mediaPage.shuffle_seed;
    }
    const timer = window.setTimeout(() => {
      queryClient.prefetchQuery({
        queryKey: ["media", "gallery", nextParams],
        queryFn: () => fetchMedia(nextParams),
      });
    }, NEXT_PAGE_PREFETCH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [mediaPage, page, queryClient, queryParams, shuffleEnabled]);

  const totalItems = mediaPage?.total ?? 0;
  const totalPages = totalItems > 0 ? Math.ceil(totalItems / pageSize) : 1;
  const hasNext = Boolean(mediaPage?.has_next);

  useEffect(() => {
    if (!mediaPage) return;
    const nextTotalPages = totalItems > 0 ? Math.ceil(totalItems / pageSize) : 1;
    if (page > nextTotalPages) {
      setPage(nextTotalPages);
    }
  }, [mediaPage, page, pageSize, totalItems]);

  useEffect(() => {
    setPage(1);
  }, [
    libraryIdParam,
    folderFilters,
    kindFilters,
    preferenceFilters,
    classificationFilters,
    tagFilters,
    missingFilter,
    debouncedSearch,
    sortBy,
    sortDirection,
    shuffleEnabled,
    pageSize,
  ]);

  const facetsQuery = useQuery({
    queryKey: ["media", "facets", libraryIdParam ?? "all"],
    queryFn: () => fetchMediaFacets(libraryIdParam),
    enabled: mediaQuery.isSuccess,
    staleTime: FACETS_STALE_TIME_MS,
    refetchOnWindowFocus: false,
  });

  useEffect(() => {
    if (!facetsQuery.data) return;
    logDebug("Facets fetched", {
      folders: facetsQuery.data.folders.length,
      kinds: facetsQuery.data.kinds.length,
      preferences: facetsQuery.data.preferences.length,
      classifications: facetsQuery.data.classifications.length,
      tags: facetsQuery.data.tags.length,
    });
  }, [facetsQuery.data, logDebug]);

  useEffect(() => {
    if (!facetsQuery.error) return;
    const error = facetsQuery.error;
    logDebug("Facets query error", error instanceof Error
      ? { name: error.name, message: error.message, stack: error.stack }
      : { error: String(error) });
  }, [facetsQuery.error, logDebug]);

  useEffect(() => {
    if (!tagsQuery.data) return;
    const availableTags = new Set(tagsQuery.data.map((tag) => tag.name));
    setSelectedTags((current) => {
      const next = new Set(Array.from(current).filter((tag) => availableTags.has(tag)));
      if (next.size === current.size) {
        return current;
      }
      return next;
    });
  }, [tagsQuery.data]);

  const [activeModalIndex, setActiveModalIndex] = useState<number | null>(null);
  const activeMedia = activeModalIndex != null ? enrichedItems[activeModalIndex] ?? null : null;

  const handleCardSelect = useCallback(
    (index: number) => {
      const target = enrichedItems[index];
      logDebug("MediaCard selected", {
        index,
        id: target?.item.id,
        previewUrl: target?.previewUrl,
        fileUrl: target?.fileUrl,
      });
      setActiveModalIndex(index);
    },
    [enrichedItems, logDebug],
  );

  const handleModalClose = useCallback(() => {
    const target = activeModalIndex != null ? enrichedItems[activeModalIndex] : null;
    logDebug("MediaModal close", {
      index: activeModalIndex,
      id: target?.item.id,
    });
    setActiveModalIndex(null);
  }, [activeModalIndex, enrichedItems, logDebug]);

  const handleModalNavigate = useCallback(
    (direction: "next" | "prev") => {
      setActiveModalIndex((current) => {
        if (current == null) return current;
        const nextIndex =
          direction === "next"
            ? Math.min(current + 1, enrichedItems.length - 1)
            : Math.max(current - 1, 0);
        const target = enrichedItems[nextIndex];
        logDebug("MediaModal navigate handler", {
          direction,
          from: current,
          to: nextIndex,
          total: enrichedItems.length,
          targetId: target?.item.id,
        });
        return nextIndex;
      });
    },
    [enrichedItems, logDebug],
  );

  useEffect(() => {
    if (activeModalIndex == null) {
      logDebug("MediaModal state", { index: null });
      return;
    }
    const target = enrichedItems[activeModalIndex];
    logDebug("MediaModal state", {
      index: activeModalIndex,
      id: target?.item.id,
      previewUrl: target?.previewUrl,
      fileUrl: target?.fileUrl,
    });
  }, [activeModalIndex, enrichedItems, logDebug]);

  const toggleShuffle = useCallback(() => {
    setShuffleEnabled((value) => {
      if (!value && shuffleSeed == null) {
        const nextSeed = Math.floor(Math.random() * 1_000_000_000);
        setShuffleSeed(nextSeed);
      }
      return !value;
    });
  }, [shuffleSeed]);

  const rerollShuffleMutation = useMutation<ShuffleRerollResponse, unknown, ShuffleRerollRequest>({
    mutationFn: (filters) => rerollShuffleKeys(filters),
    onMutate: (filters) => {
      logDebug("Shuffle reroll requested", { filters });
    },
    onSuccess: (result, filters) => {
      logDebug("Shuffle reroll success", { filters, updated: result.updated });
      queryClient.invalidateQueries({ queryKey });
      mediaQuery.refetch();
    },
    onError: (error, filters) => {
      logDebug("Shuffle reroll error", {
        filters,
        error:
          error instanceof Error
            ? { name: error.name, message: error.message, stack: error.stack }
            : String(error),
      });
    },
  });

  const applyUpdatedMediaItem = useCallback(
    (updated: MediaItem, request?: unknown) => {
      const cachedPages = queryClient.getQueriesData<MediaPage>({
        queryKey: ["media", "gallery"],
      });
      const previousItem = findMediaItem(cachedPages, updated.id);

      for (const [galleryQueryKey, page] of cachedPages) {
        queryClient.setQueryData<MediaPage>(
          galleryQueryKey,
          updateMediaPageForQuery(page, galleryQueryKey, updated.id, () => updated),
        );
      }

      if (previousItem) {
        const cachedFacets = queryClient.getQueriesData<MediaFacets>({
          queryKey: ["media", "facets"],
        });
        for (const [facetQueryKey, facets] of cachedFacets) {
          if (!queryMatchesFacetLibrary(facetQueryKey, updated.library_id)) {
            continue;
          }
          queryClient.setQueryData<MediaFacets>(
            facetQueryKey,
            updateMediaFacets(facets, previousItem, updated),
          );
        }
      }

      queryClient.invalidateQueries({ queryKey: ["tags"] });
      queryClient.invalidateQueries({ queryKey: ["admin", "queue-status"] });
      logDebug("Media item cache updated", {
        id: updated.id,
        request,
        tags: updated.tags,
        redownload_requested: updated.redownload_requested,
      });
    },
    [logDebug, queryClient],
  );

  const trashDislikedMutation = useMutation<TrashDislikedSummary, unknown, number>({
    mutationFn: (targetLibraryId) => trashDislikedMedia(targetLibraryId),
    onMutate: (libraryId) => {
      setTrashSummary(null);
      logDebug("Trash disliked requested", { libraryId });
    },
    onSuccess: (result, libraryId) => {
      setTrashSummary(result);
      logDebug("Trash disliked success", { libraryId, result });
      queryClient.invalidateQueries({ queryKey: ["media"] });
      queryClient.invalidateQueries({ queryKey: ["media", "facets"] });
    },
    onError: (error, libraryId) => {
      setTrashSummary(null);
      logDebug("Trash disliked error", {
        libraryId,
        error:
          error instanceof Error
            ? { name: error.name, message: error.message, stack: error.stack }
            : String(error),
      });
    },
  });

  const updateMediaMutation = useMutation<
    MediaItem,
    unknown,
    MediaUpdateMutationVariables,
    MediaUpdateMutationContext
  >({
    mutationFn: ({ mediaId, payload }) =>
      updateMedia(mediaId, payload),
    onMutate: async (variables) => {
      await queryClient.cancelQueries({ queryKey: ["media", "gallery"] });

      const previousPages = queryClient.getQueriesData<MediaPage>({
        queryKey: ["media", "gallery"],
      });
      const previousFacets = queryClient.getQueriesData<MediaFacets>({
        queryKey: ["media", "facets"],
      });
      const previousItem = findMediaItem(previousPages, variables.mediaId);

      if (!previousItem) {
        return {
          previousFacets,
          previousItem: null,
          previousPages,
        };
      }

      const optimisticItem = applyMediaUpdate(previousItem, variables.payload);
      for (const [galleryQueryKey, page] of previousPages) {
        queryClient.setQueryData<MediaPage>(
          galleryQueryKey,
          updateMediaPageForQuery(page, galleryQueryKey, variables.mediaId, () => optimisticItem),
        );
      }

      for (const [facetQueryKey, facets] of previousFacets) {
        if (!queryMatchesFacetLibrary(facetQueryKey, previousItem.library_id)) {
          continue;
        }
        queryClient.setQueryData<MediaFacets>(
          facetQueryKey,
          updateMediaFacets(facets, previousItem, optimisticItem),
        );
      }

      return {
        previousFacets,
        previousItem,
        previousPages,
      };
    },
    onSuccess: (updated, variables) => {
      logDebug("Preference update success", {
        updatedId: updated.id,
        preference: updated.preference,
        request: variables,
      });
      applyUpdatedMediaItem(updated, variables);
    },
    onError: (error, variables, context) => {
      for (const [cachedQueryKey, page] of context?.previousPages ?? []) {
        queryClient.setQueryData(cachedQueryKey, page);
      }
      for (const [cachedQueryKey, facets] of context?.previousFacets ?? []) {
        queryClient.setQueryData(cachedQueryKey, facets);
      }
      logDebug("Preference update error", {
        request: variables,
        error:
          error instanceof Error
            ? { name: error.name, message: error.message, stack: error.stack }
            : String(error),
      });
    },
  });

  const toggleMediaTagMutation = useMutation({
    mutationFn: ({ mediaId, tagName }: { mediaId: number; tagName: string }) =>
      toggleMediaTag(mediaId, { name: tagName }),
    onSuccess: (updated, variables) => {
      applyUpdatedMediaItem(updated, variables);
    },
  });

  const redownloadMutation = useMutation({
    mutationFn: ({
      mediaId,
      requested,
      reason,
    }: {
      mediaId: number;
      requested: boolean;
      reason?: string;
    }) =>
      requested
        ? flagMediaForRedownload(mediaId, { reason })
        : clearMediaRedownload(mediaId),
    onSuccess: (updated, variables) => {
      applyUpdatedMediaItem(updated, variables);
    },
  });

  const handleSetPreference = useCallback(
    (mediaId: number, preference: MediaPreference) => {
      logDebug("Preference update requested", { mediaId, preference });
      setPendingPreferenceIds((current) => {
        const next = new Set(current);
        next.add(mediaId);
        return next;
      });
      updateMediaMutation.mutate(
        { mediaId, payload: { preference } },
        {
          onSettled: () => {
            setPendingPreferenceIds((current) => {
              const next = new Set(current);
              next.delete(mediaId);
              return next;
            });
            logDebug("Preference update settled", { mediaId, preference });
          },
        },
      );
    },
    [logDebug, updateMediaMutation],
  );

  useEffect(() => {
    if (!pendingPreferenceIds.size) return;
    logDebug("Pending preference updates", Array.from(pendingPreferenceIds));
  }, [logDebug, pendingPreferenceIds]);

  const handleToggleTag = useCallback(
    (mediaId: number, tagName: string) => {
      const normalisedTag = tagName.trim();
      if (!normalisedTag) return;
      setPendingTagIds((current) => {
        const next = new Set(current);
        next.add(mediaId);
        return next;
      });
      toggleMediaTagMutation.mutate(
        { mediaId, tagName: normalisedTag },
        {
          onSettled: () => {
            setPendingTagIds((current) => {
              const next = new Set(current);
              next.delete(mediaId);
              return next;
            });
          },
        },
      );
    },
    [toggleMediaTagMutation],
  );

  const handleSetRedownload = useCallback(
    (mediaId: number, requested: boolean, reason?: string) => {
      setPendingRedownloadIds((current) => {
        const next = new Set(current);
        next.add(mediaId);
        return next;
      });
      redownloadMutation.mutate(
        { mediaId, requested, reason },
        {
          onSettled: () => {
            setPendingRedownloadIds((current) => {
              const next = new Set(current);
              next.delete(mediaId);
              return next;
            });
          },
        },
      );
    },
    [redownloadMutation],
  );

  const toggleSetValue = useCallback(<T,>(setter: Dispatch<SetStateAction<Set<T>>>, value: T) => {
    setter((current) => {
      const next = new Set(current);
      if (next.has(value)) {
        next.delete(value);
      } else {
        next.add(value);
      }
      return next;
    });
  }, []);

  const clearFilters = () => {
    setSelectedFolders(new Set());
    setSelectedKinds(new Set());
    setSelectedPreferences(new Set());
    setSelectedClassifications(new Set());
    setSelectedTags(new Set());
    setMissingFilter("all");
  };

  return (
    <div className="space-y-4">
      <GalleryToolbar
        search={search}
        onSearchChange={setSearch}
        shuffleEnabled={shuffleEnabled}
        onShuffleToggle={toggleShuffle}
        sortValue={`${sortBy}:${sortDirection}`}
        onSortChange={(value) => {
          const [nextSortBy, nextSortDirection] = value.split(":");
          setSortBy((nextSortBy as MediaListParams["sort_by"]) ?? "created_at");
          setSortDirection((nextSortDirection as MediaListParams["sort_direction"]) ?? "desc");
        }}
        page={page}
        totalPages={totalPages}
        totalItems={totalItems}
        hasNext={hasNext}
        isFetching={mediaQuery.isFetching}
        pageSize={pageSize}
        onPageSizeChange={setPageSize}
        onPageChange={setPage}
        onRefresh={() => mediaQuery.refetch()}
      />
      {shuffleEnabled && (
        <div className="space-y-1 rounded border border-emerald-500/40 bg-emerald-500/10 px-3 py-2">
          <div className="flex flex-wrap items-center gap-2 text-xs text-emerald-200">
            <span className="font-semibold uppercase tracking-wide">Shuffle</span>
            <span className="text-neutral-300">seed: {shuffleSeed ?? "-"}</span>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-neutral-300">
            <button
              type="button"
              onClick={() => rerollShuffleMutation.mutate(rerollFilters)}
              disabled={rerollShuffleMutation.isPending}
              className={`rounded border px-2 py-1 transition ${
                rerollShuffleMutation.isPending
                  ? "cursor-not-allowed border-emerald-500/40 text-emerald-300/70"
                  : "border-emerald-500/70 text-emerald-100 hover:border-emerald-400 hover:text-emerald-50"
              }`}
            >
              {rerollShuffleMutation.isPending ? "Rerolling..." : "Reroll order"}
            </button>
            {rerollShuffleMutation.isPending && (
              <span className="text-neutral-400">Recomputing shuffle keys…</span>
            )}
            {!rerollShuffleMutation.isPending &&
              rerollShuffleMutation.data &&
              rerollShuffleMutation.data.updated > 0 && (
                <span className="text-neutral-400">
                  Updated {rerollShuffleMutation.data.updated}{" "}
                  {rerollShuffleMutation.data.updated === 1 ? "item" : "items"}.
                </span>
              )}
            {!rerollShuffleMutation.isPending &&
              rerollShuffleMutation.data &&
              rerollShuffleMutation.data.updated === 0 && (
                <span className="text-neutral-400">No items matched the current filters.</span>
              )}
            {rerollShuffleMutation.isError && (
              <span className="text-red-300">Failed to reroll shuffle order.</span>
            )}
          </div>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
        <GalleryFilters
          facets={facetsQuery.data}
          isLoading={facetsQuery.isLoading}
          selectedFolders={selectedFolders}
          onToggleFolder={(folder) => toggleSetValue(setSelectedFolders, folder)}
          selectedKinds={selectedKinds}
          onToggleKind={(kind) => toggleSetValue(setSelectedKinds, kind)}
          selectedPreferences={selectedPreferences}
          onTogglePreference={(pref) => toggleSetValue(setSelectedPreferences, pref)}
          selectedClassifications={selectedClassifications}
          onToggleClassification={(classification) =>
            toggleSetValue(setSelectedClassifications, classification)
          }
          selectedTags={selectedTags}
          onToggleTag={(tag) => toggleSetValue(setSelectedTags, tag)}
          missingFilter={missingFilter}
          onMissingFilterChange={setMissingFilter}
          onClear={clearFilters}
        />

        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-3 text-sm text-neutral-300">
            <label className="text-neutral-400" htmlFor="gallery-library-filter">
              Library
            </label>
            <select
              id="gallery-library-filter"
              className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-neutral-100 focus:border-neutral-500 focus:outline-none"
              value={libraryFilter === "all" ? "all" : String(libraryFilter)}
              onChange={(event) => {
                const value = event.target.value;
                setLibraryFilter(value === "all" ? "all" : Number(value));
              }}
            >
              <option value="all">All libraries</option>
              {libraries.map((library) => (
                <option key={library.id} value={library.id}>
                  {library.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              className={`rounded border px-2 py-1 text-xs transition ${
                libraryIdParam == null || trashDislikedMutation.isPending
                  ? "cursor-not-allowed border-neutral-800 text-neutral-600"
                  : "border-red-600/60 text-red-200 hover:border-red-500 hover:text-red-100"
              }`}
              onClick={() => {
                if (libraryIdParam == null) return;
                trashDislikedMutation.mutate(libraryIdParam);
              }}
              disabled={libraryIdParam == null || trashDislikedMutation.isPending}
              title={
                libraryIdParam == null
                  ? "Select a library to move disliked media to trash"
                  : "Move disliked media to the library trash folder"
              }
            >
              {trashDislikedMutation.isPending ? "Moving disliked..." : "Trash disliked media"}
            </button>
          </div>

          {(trashStatusMessage || trashDislikedMutation.isError) && (
            <div className="space-y-1 text-xs">
              {trashStatusMessage && <p className="text-neutral-500">{trashStatusMessage}</p>}
              {trashSummary && trashSummary.missing_details.length > 0 && (
                <div className="space-y-1 text-neutral-500">
                  <p>
                    Removed missing files (showing{" "}
                    {Math.min(trashSummary.missing_details.length, TRASH_DETAIL_LIMIT)} of{" "}
                    {trashSummary.missing_details.length}):
                  </p>
                  <ul className="list-disc space-y-0.5 pl-4">
                    {trashSummary.missing_details.slice(0, TRASH_DETAIL_LIMIT).map((item) => (
                      <li key={`missing-${item.media_id}`}>{item.path}</li>
                    ))}
                    {trashSummary.missing_details.length > TRASH_DETAIL_LIMIT && (
                      <li>…and more</li>
                    )}
                  </ul>
                </div>
              )}
              {trashSummary && trashSummary.failure_details.length > 0 && (
                <div className="space-y-1 text-red-300">
                  <p>
                    Failed to move (showing{" "}
                    {Math.min(trashSummary.failure_details.length, TRASH_DETAIL_LIMIT)} of{" "}
                    {trashSummary.failure_details.length}):
                  </p>
                  <ul className="list-disc space-y-0.5 pl-4">
                    {trashSummary.failure_details.slice(0, TRASH_DETAIL_LIMIT).map((item) => (
                      <li key={`failure-${item.media_id}`}>
                        {item.path} — {item.reason}
                      </li>
                    ))}
                    {trashSummary.failure_details.length > TRASH_DETAIL_LIMIT && (
                      <li>…and more</li>
                    )}
                  </ul>
                </div>
              )}
              {trashDislikedMutation.isError && (
                <p className="text-red-400">Failed to move disliked media to trash.</p>
              )}
            </div>
          )}

          {mediaQuery.isLoading ? (
            <div className="flex h-64 items-center justify-center rounded-lg border border-neutral-800 bg-neutral-950/60 text-sm text-neutral-400">
              Loading media...
            </div>
          ) : mediaQuery.isError ? (
            <div className="flex h-64 items-center justify-center rounded-lg border border-red-700/60 bg-red-950/30 text-sm text-red-300">
              Failed to load media.
            </div>
          ) : enrichedItems.length === 0 ? (
            <div className="flex h-64 items-center justify-center rounded-lg border border-neutral-800 bg-neutral-950/60 text-sm text-neutral-400">
              No media found for the current filters.
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4">
              {enrichedItems.map((media, index) => (
                <MediaCard
                  key={media.item.id}
                  media={media}
                  onSelect={() => handleCardSelect(index)}
                  onDebug={logDebug}
                />
              ))}
            </div>
          )}

          {mediaQuery.isFetching && !mediaQuery.isLoading && (
            <p className="text-xs text-neutral-500">Updating results…</p>
          )}
        </div>
      </div>

      {activeModalIndex != null && enrichedItems.length > 0 && (
        <MediaModal
          items={enrichedItems}
          availableTags={tagsQuery.data ?? []}
          tagShortcuts={tagShortcuts}
          modalShortcuts={modalShortcuts}
          initialIndex={activeModalIndex}
          onClose={handleModalClose}
          onNavigate={handleModalNavigate}
          onSetPreference={(mediaId, preference) => handleSetPreference(mediaId, preference)}
          onToggleTag={handleToggleTag}
          onSetRedownload={handleSetRedownload}
          isPreferenceUpdating={Boolean(pendingPreferenceIds.has(activeMedia?.item.id ?? -1))}
          isTagUpdating={Boolean(pendingTagIds.has(activeMedia?.item.id ?? -1))}
          isRedownloadUpdating={Boolean(pendingRedownloadIds.has(activeMedia?.item.id ?? -1))}
          onToggleShuffle={toggleShuffle}
          onDebug={logDebug}
        />
      )}

      {debugEnabled && (
        <section className="mt-6 space-y-3 rounded-lg border border-neutral-800 bg-neutral-950/80 p-4 font-mono text-xs text-neutral-300">
          <div className="flex items-center justify-between">
            <span className="font-semibold uppercase tracking-wide text-neutral-400">
              Debug Log ({debugMessages.length})
            </span>
            <button
              type="button"
              onClick={clearDebug}
              className="rounded border border-neutral-700 px-2 py-1 text-neutral-400 transition hover:border-neutral-500 hover:text-neutral-100"
            >
              Clear
            </button>
          </div>
          <div className="max-h-64 space-y-2 overflow-y-auto">
            {debugMessages.length === 0 ? (
              <p className="text-neutral-500">No debug messages yet.</p>
            ) : (
              debugMessages.map((entry, index) => (
                <pre
                  key={`${index}-${entry.slice(0, 10)}`}
                  className="whitespace-pre-wrap break-words rounded border border-neutral-800 bg-neutral-950/90 p-2"
                >
                  {entry}
                </pre>
              ))
            )}
          </div>
        </section>
      )}
    </div>
  );
}

export default GallerySection;











