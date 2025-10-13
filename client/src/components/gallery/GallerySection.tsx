import type { ChangeEvent, Dispatch, ReactNode, SetStateAction } from "react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  type FacetCount,
  type Library,
  type MediaClassification,
  type MediaItem,
  type MediaKind,
  type MediaPreference,
  type MediaUpdatePayload,
  type TrashDislikedSummary,
  fetchMedia,
  fetchMediaFacets,
  trashDislikedMedia,
  updateMedia,
} from "../../lib/api";

const SHUFFLE_ENABLED_KEY = "gallery.shuffle.enabled";
const SHUFFLE_SEED_KEY = "gallery.shuffle.seed";
const DEFAULT_PAGE_SIZE = 48;
const MODAL_VOLUME_KEY = "gallery.modal.volume";
const MODAL_MUTED_KEY = "gallery.modal.muted";
const MODAL_DELAY_KEY = "gallery.modal.autoadvance.delay";
const MODAL_AUTO_ADVANCE_KEY = "gallery.modal.autoadvance.enabled";
const DEFAULT_AUTO_ADVANCE_DELAY_MS = 5000;
const AUTO_ADVANCE_OPTIONS_MS = [3000, 5000, 10000, 15000, 30000];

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

function buildMediaUrls(item: Pick<MediaItem, "preview_url" | "file_url">, apiBaseUrl: string) {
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
  const kindLabel = item.kind.toUpperCase();
  const classificationLabel = item.classification.replace(/_/g, " ");

  let previewContent: ReactNode | null = null;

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

  if (previewUrl && !previewError) {
    if (item.kind === "video") {
      previewContent = (
        <video
          src={previewUrl}
          playsInline
          muted
          preload="metadata"
          onLoadedData={(event) => {
            try {
              event.currentTarget.currentTime = 0;
              event.currentTarget.pause();
            } catch {
              // ignore seek errors
            }
          }}
          onLoadedMetadata={(event) =>
            onDebug?.("MediaCard video metadata", {
              id: item.id,
              previewUrl,
              fileUrl,
              dimensions: {
                width: event.currentTarget.videoWidth,
                height: event.currentTarget.videoHeight,
              },
              duration: event.currentTarget.duration,
            })
          }
          onError={() => setPreviewError("Video preview failed to load")}
          className="h-full w-full flex-1 object-cover transition-transform duration-200 group-hover:scale-105"
        />
      );
    } else if (item.kind === "image" || item.kind === "gif") {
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
      className="group relative flex h-56 w-full flex-col overflow-hidden rounded-lg border border-neutral-800 bg-neutral-900/60 text-left shadow-md transition hover:border-neutral-600 hover:shadow-lg"
    >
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
            selectedTags.size === 0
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
          <label htmlFor="gallery-page-size">Page size</label>
          <select
            id="gallery-page-size"
            value={pageSize}
            onChange={(event) => onPageSizeChange(Number(event.target.value))}
            className="rounded border border-neutral-700 bg-neutral-950 px-2 py-1 text-neutral-100"
          >
            {[24, 48, 96, 144, 192].map((size) => (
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
  initialIndex: number;
  onClose: () => void;
  onNavigate: (direction: "next" | "prev") => void;
  onSetPreference: (mediaId: number, preference: MediaPreference) => void;
  onToggleShuffle: () => void;
  isPreferenceUpdating: boolean;
  onDebug?: (event: string, payload?: unknown) => void;
}

function MediaModal({ items, initialIndex, onClose, onNavigate, onSetPreference, onToggleShuffle, isPreferenceUpdating, onDebug }: MediaModalProps) {
  const [currentIndex, setCurrentIndex] = useState(initialIndex);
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
  const likedPreference: MediaPreference = "liked";
  const dislikedPreference: MediaPreference = "disliked";
  const neutralPreference: MediaPreference = "neutral";
  const [mediaError, setMediaError] = useState<string | null>(null);

  useEffect(() => setCurrentIndex(initialIndex), [initialIndex]);

  const current = items[currentIndex];
  const item = current?.item;
  const previewUrl = current?.previewUrl ?? null;
  const mediaFileUrl = current?.fileUrl ?? current?.previewUrl ?? null;
  const preference = current?.preference ?? item?.preference ?? neutralPreference;
  const hasNext = currentIndex < items.length - 1;
  const hasPrev = currentIndex > 0;

  useEffect(() => {
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = "";
    };
  }, []);

  const navigate = useCallback(
    (direction: "next" | "prev") => {
      setCurrentIndex((idx) => {
        let target = idx;
        if (direction === "next" && idx < items.length - 1) {
          target = idx + 1;
        } else if (direction === "prev" && idx > 0) {
          target = idx - 1;
        }
        if (target !== idx) {
          onDebug?.("MediaModal navigate request", {
            direction,
            from: idx,
            to: target,
            total: items.length,
          });
          onNavigate(direction);
        } else {
          onDebug?.("MediaModal navigate boundary", {
            direction,
            index: idx,
            total: items.length,
          });
        }
        return target;
      });
    },
    [items.length, onDebug, onNavigate],
  );

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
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

      if (lower === "s") {
        event.preventDefault();
        onToggleShuffle();
        return;
      }

      if (lower === "m") {
        event.preventDefault();
        setMuted((value) => !value);
        return;
      }

      if (lower === "l" && item) {
        event.preventDefault();
        onSetPreference(item.id, likedPreference);
        return;
      }

      if (lower === "d" && item) {
        event.preventDefault();
        onSetPreference(item.id, dislikedPreference);
        return;
      }

      if (event.code === "Space") {
        event.preventDefault();
        setAutoAdvance((value) => !value);
        return;
      }
    };

    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [item, navigate, onClose, onSetPreference, onToggleShuffle]);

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
    return () => {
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
          className="max-h-[70vh] w-full rounded-lg"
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
          className="max-h-[70vh] w-auto rounded-lg object-contain"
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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-6">
      <div className="relative flex max-h-[90vh] w-full max-w-5xl flex-col gap-4 overflow-hidden rounded-lg border border-neutral-700 bg-neutral-950 p-6">
        <button
          type="button"
          onClick={onClose}
          className="absolute right-4 top-4 text-sm text-neutral-400 transition hover:text-neutral-100"
        >
          Close
        </button>
        <div className="flex flex-col gap-4 overflow-auto">
          <div className="flex items-center justify-between text-sm text-neutral-400">
            <span className="font-medium text-neutral-100">{item.filename}</span>
            <div className="flex gap-3 text-xs uppercase tracking-wide">
              <span>{item.kind}</span>
              <span>{item.classification}</span>
              <span>{preference}</span>
            </div>
          </div>
      <div className="flex items-center justify-center">{mediaContent}</div>
      {mediaError && (
        <div className="rounded border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
          {mediaError}
        </div>
      )}
          <div className="grid gap-2 text-xs text-neutral-400 md:grid-cols-2">
            <span>Path: {item.path}</span>
            <span>Library: {item.library_id}</span>
            {item.relative_dir && <span>Folder: {item.relative_dir}</span>}
            {item.size_bytes && <span>Size: {(item.size_bytes / (1024 * 1024)).toFixed(2)} MB</span>}
            {item.duration_ms && <span>Duration: {(item.duration_ms / 1000).toFixed(1)} s</span>}
            {item.width && item.height && <span>Resolution: {item.width}×{item.height}</span>}
          </div>
        </div>
        <div className="mt-2 flex flex-col gap-3 text-xs text-neutral-400 sm:flex-row sm:items-center sm:justify-between">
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
        </div>
      </div>
    </div>
  );
}

interface GallerySectionProps {
  libraries: Library[];
}

export function GallerySection({ libraries }: GallerySectionProps) {
  const queryClient = useQueryClient();
  const apiBaseUrl = useMemo(
    () => import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000/api",
    [],
  );

  const [libraryFilter, setLibraryFilter] = useState<number | "all">("all");
  const [trashSummary, setTrashSummary] = useState<TrashDislikedSummary | null>(null);
  const [selectedFolders, setSelectedFolders] = useState<Set<string>>(new Set());
  const [selectedKinds, setSelectedKinds] = useState<Set<MediaKind>>(new Set());
  const [selectedPreferences, setSelectedPreferences] = useState<Set<MediaPreference>>(new Set());
  const [selectedClassifications, setSelectedClassifications] = useState<Set<MediaClassification>>(new Set());
  const [selectedTags, setSelectedTags] = useState<Set<string>>(new Set());
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search, 300);

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);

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
    const parts = [
      `Moved ${trashSummary.moved} file${trashSummary.moved === 1 ? "" : "s"} to trash`,
    ];
    if (skippedTotal) {
      parts.push(`skipped ${skippedTotal}`);
    }
    if (trashSummary.failed) {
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
    };
    if (libraryIdParam != null) params.library_id = libraryIdParam;
    if (folderFilters.length) params.folders = folderFilters;
    if (kindFilters.length) params.kinds = kindFilters;
    if (preferenceFilters.length) params.preferences = preferenceFilters;
    if (classificationFilters.length) params.classifications = classificationFilters;
    if (tagFilters.length) params.tags = tagFilters;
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
    debouncedSearch,
    shuffleEnabled,
    shuffleSeed,
  ]);

  const queryKey = useMemo(() => ["media", "gallery", queryParams], [queryParams]);

  const mediaQuery = useQuery({
    queryKey,
    queryFn: () => fetchMedia(queryParams),
    keepPreviousData: true,
  });

  const mediaPage = mediaQuery.data;
  const mediaItems = mediaPage?.items ?? [];
  const [preferenceOverrides, setPreferenceOverrides] = useState<Record<number, MediaPreference>>({});
  const [pendingPreferenceIds, setPendingPreferenceIds] = useState<Set<number>>(new Set());
  const debugEnabled = import.meta.env.DEV;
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
        const preference = preferenceOverrides[item.id] ?? item.preference;
        return { item: { ...item, preference }, ...urls, preference } satisfies EnrichedMedia;
      }),
    [mediaItems, apiBaseUrl, preferenceOverrides],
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
    queryClient.prefetchQuery({
      queryKey: ["media", "gallery", nextParams],
      queryFn: () => fetchMedia(nextParams),
    });
  }, [mediaPage, page, queryClient, queryParams, shuffleEnabled]);

  const totalItems = mediaPage?.total ?? 0;
  const totalPages = totalItems > 0 ? Math.ceil(totalItems / pageSize) : 1;
  const hasNext = Boolean(mediaPage?.has_next);

  useEffect(() => {
    setPreferenceOverrides((current) => {
      const updated = { ...current };
      let changed = false;
      for (const item of mediaItems) {
        if (updated[item.id] && updated[item.id] === item.preference) {
          delete updated[item.id];
          changed = true;
        }
      }
      return changed ? updated : current;
    });
  }, [mediaItems]);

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
    debouncedSearch,
    shuffleEnabled,
    pageSize,
  ]);

  const facetsQuery = useQuery({
    queryKey: ["media", "facets", libraryIdParam ?? "all"],
    queryFn: () => fetchMediaFacets(libraryIdParam),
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

  const updateMediaMutation = useMutation({
    mutationFn: ({ mediaId, payload }: { mediaId: number; payload: MediaUpdatePayload }) =>
      updateMedia(mediaId, payload),
    onSuccess: (updated, variables) => {
      logDebug("Preference update success", {
        updatedId: updated.id,
        preference: updated.preference,
        request: variables,
      });
      queryClient.invalidateQueries({ queryKey: ["media"] });
      queryClient.invalidateQueries({ queryKey: ["media", "facets"] });
    },
    onError: (error, variables) => {
      setPreferenceOverrides((current) => {
        const updated = { ...current };
        if (updated[variables.mediaId]) {
          delete updated[variables.mediaId];
          return updated;
        }
        return current;
      });
      logDebug("Preference update error", {
        request: variables,
        error:
          error instanceof Error
            ? { name: error.name, message: error.message, stack: error.stack }
            : String(error),
      });
    },
  });

  const handleSetPreference = useCallback(
    (mediaId: number, preference: MediaPreference) => {
      logDebug("Preference update requested", { mediaId, preference });
      setPreferenceOverrides((current) => ({ ...current, [mediaId]: preference }));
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
  };

  return (
    <div className="space-y-4">
      <GalleryToolbar
        search={search}
        onSearchChange={setSearch}
        shuffleEnabled={shuffleEnabled}
        onShuffleToggle={toggleShuffle}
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
        <div className="flex items-center gap-2 rounded border border-emerald-500/40 bg-emerald-500/10 px-3 py-1 text-xs text-emerald-200">
          <span className="font-semibold uppercase tracking-wide">Shuffle</span>
          <span className="text-neutral-300">seed: {shuffleSeed ?? "—"}</span>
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
          initialIndex={activeModalIndex}
          onClose={handleModalClose}
          onNavigate={handleModalNavigate}
          onSetPreference={(mediaId, preference) => handleSetPreference(mediaId, preference)}
          isPreferenceUpdating={Boolean(pendingPreferenceIds.has(activeMedia?.item.id ?? -1))}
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











