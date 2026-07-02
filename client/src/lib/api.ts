import axios, { AxiosError, AxiosRequestConfig } from "axios";

function normaliseBrowserHostname(hostname: string): string {
  const trimmed = hostname.trim();
  if (trimmed === "0.0.0.0" || trimmed === "::" || trimmed === "[::]") {
    return "127.0.0.1";
  }
  return trimmed;
}

export function resolveApiBaseUrl(): string {
  // Let deploys override explicitly, otherwise fall back based on how the UI is served.
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (configured && configured.trim().length > 0) {
    return configured;
  }

  if (typeof window === "undefined") {
    return "http://127.0.0.1:8000/api";
  }

  const apiOrigin = new URL(window.location.origin);
  apiOrigin.hostname = normaliseBrowserHostname(apiOrigin.hostname);
  if (import.meta.env.DEV) {
    // In dev mode the API still runs on 8000 even when the UI is served from another port.
    apiOrigin.port = "8000";
  }
  apiOrigin.pathname = "/api";
  apiOrigin.search = "";
  apiOrigin.hash = "";
  return apiOrigin.toString();
}

export const API_BASE_URL = resolveApiBaseUrl();

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    "Content-Type": "application/json",
  },
  paramsSerializer: (params) => {
    const searchParams = new URLSearchParams();
    Object.entries(params ?? {}).forEach(([key, value]) => {
      if (value == null) return;
      if (Array.isArray(value)) {
        value.forEach((entry) => {
          if (entry == null) return;
          searchParams.append(key, String(entry));
        });
        return;
      }
      searchParams.append(key, String(value));
    });
    return searchParams.toString();
  },
});

const RETRYABLE_STATUS = new Set([502, 503, 504]);
const RETRYABLE_METHODS = new Set(["get", "head"]);
const RETRYABLE_CODES = new Set(["ECONNABORTED", "ETIMEDOUT"]);

type RetryableConfig = AxiosRequestConfig & { __retry?: boolean };

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function shouldRetry(config: RetryableConfig, error: AxiosError): boolean {
  if (config.__retry) return false;
  const method = (config.method ?? "get").toLowerCase();
  if (!RETRYABLE_METHODS.has(method)) return false;
  const status = error.response?.status;
  if (status != null && !RETRYABLE_STATUS.has(status)) return false;
  if (error.code && !RETRYABLE_CODES.has(error.code)) return false;
  return true;
}

function normaliseError(error: AxiosError): Error {
  const status = error.response?.status;
  const detail = (error.response?.data as { detail?: unknown } | undefined)?.detail;
  if (detail) {
    return new Error(String(detail));
  }
  if (status) {
    return new Error(`Request failed with status ${status}`);
  }
  if (error.code) {
    return new Error(`Network error (${error.code})`);
  }
  return new Error(error.message || "Network error");
}

api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const config = (error.config ?? {}) as RetryableConfig;
    if (shouldRetry(config, error)) {
      config.__retry = true;
      await delay(250);
      return api.request(config);
    }
    return Promise.reject(normaliseError(error));
  },
);

export interface LibraryPath {
  id: number;
  path: string;
  recursive: boolean;
}

export interface Library {
  id: number;
  name: string;
  root_path: string | null;
  include_patterns: string | null;
  exclude_patterns: string | null;
  recursive: boolean;
  created_at: string;
  updated_at: string;
  paths: LibraryPath[];
}

export interface LibraryCreatePayload {
  name: string;
  root_path?: string | null;
  include_patterns?: string | null;
  exclude_patterns?: string | null;
  recursive?: boolean;
  paths?: Array<{ path: string; recursive: boolean }>;
}

export interface LibraryUpdatePayload {
  name?: string | null;
  root_path?: string | null;
  include_patterns?: string | null;
  exclude_patterns?: string | null;
  recursive?: boolean | null;
  paths?: Array<{ path: string; recursive: boolean }>;
}

export interface LibraryImportPayload {
  source_path: string;
  move?: boolean;
  conflict?: "rename" | "overwrite" | "skip";
  preserve_structure?: boolean;
  tags?: string[];
  preference?: MediaPreference;
  conflict_resolutions?: ConflictResolution[];
}

export interface LibraryMigratePayload {
  destination_path: string;
  conflict?: "rename" | "overwrite" | "skip";
  update_library_paths?: boolean;
  merge_destination?: boolean;
  preference?: MediaPreference;
  conflict_resolutions?: ConflictResolution[];
  merge_into_existing?: boolean;
}

export interface ConflictResolution {
  conflict_id: string;
  action: "keep_source" | "keep_destination" | "keep_both";
  rename_to?: string | null;
}

export interface ConflictPreviewEntry {
  conflict_id: string;
  source_path: string;
  destination_path: string;
  source_size: number | null;
  destination_size: number | null;
  source_modified: string | null;
  destination_modified: string | null;
}

export interface ConflictPreviewResponse {
  total: number;
  returned: number;
  conflicts: ConflictPreviewEntry[];
}

export interface LibraryImportPreviewPayload {
  source_path: string;
  preserve_structure?: boolean;
  limit?: number;
}

export interface LibraryMigratePreviewPayload {
  destination_path: string;
  limit?: number;
  allow_existing_root?: boolean;
}

export interface TagSummary {
  id: number;
  name: string;
  color: string | null;
  created_at: string;
  usage_count: number;
}

export interface TagCreatePayload {
  name: string;
  color?: string | null;
}

export interface TagUpdatePayload {
  name?: string | null;
  color?: string | null;
}

export type MediaPreference = "neutral" | "liked" | "favorite" | "disliked";

export type MediaKind = "image" | "gif" | "video" | "audio";

export type MediaClassification =
  | "unclassified"
  | "general"
  | "personal"
  | "sensitive"
  | "archive";

export interface MediaItem {
  id: number;
  library_id: number;
  path: string;
  physical_path: string | null;
  filename: string;
  extension: string;
  kind: MediaKind;
  preference: MediaPreference;
  classification: MediaClassification;
  size_bytes: number | null;
  duration_ms: number | null;
  width: number | null;
  height: number | null;
  codec: string | null;
  bitrate: number | null;
  fps: number | null;
  sha1: string | null;
  phash: string | null;
  captured_at: string | null;
  modified_at: string;
  created_at: string;
  is_missing: boolean;
  relative_dir: string | null;
  tags: string[];
  preview_url: string;
  file_url: string;
  redownload_requested: boolean;
  redownload_reason: string | null;
  redownload_requested_at: string | null;
}

export interface MediaUpdatePayload {
  preference?: MediaPreference;
  classification?: MediaClassification;
}

export interface MediaListParams {
  library_id?: number;
  folders?: string[];
  kinds?: MediaKind[];
  preferences?: MediaPreference[];
  classifications?: MediaClassification[];
  tags?: string[];
  is_missing?: boolean;
  search?: string;
  page?: number;
  page_size?: number;
  sort_by?: "created_at" | "modified_at" | "filename" | "size_bytes";
  sort_direction?: "asc" | "desc";
  shuffle?: boolean;
  shuffle_seed?: number;
}

export interface MediaPage {
  items: MediaItem[];
  total: number;
  page: number;
  page_size: number;
  has_next: boolean;
  has_previous: boolean;
  shuffle_seed?: number | null;
}

export interface ShuffleRerollRequest {
  library_id?: number;
  folders?: string[];
  kinds?: MediaKind[];
  preferences?: MediaPreference[];
  classifications?: MediaClassification[];
  tags?: string[];
  search?: string;
}

export interface ShuffleRerollResponse {
  updated: number;
}

export interface FacetCount {
  value: string;
  count: number;
}

export interface MediaFacets {
  folders: FacetCount[];
  kinds: FacetCount[];
  preferences: FacetCount[];
  classifications: FacetCount[];
  tags: FacetCount[];
}

export interface ScanRequestBody {
  paths?: Array<{ path: string; recursive: boolean }>;
  tags?: string[];
  preference?: MediaPreference;
  persist_paths?: boolean;
  apply_preference_to_existing?: boolean;
  mark_missing?: boolean;
}

export interface TrashDislikedSummary {
  library_id: number;
  moved: number;
  skipped_missing: number;
  skipped_outside_library: number;
  skipped_already_trashed: number;
  failed: number;
  trash_directories: string[];
  removed_missing: number;
  missing_details: Array<{
    media_id: number;
    path: string;
    reason?: string | null;
  }>;
  failure_details: Array<{
    media_id: number;
    path: string;
    reason: string;
  }>;
}

export interface ToggleMediaTagPayload {
  name: string;
}

export interface MediaRedownloadPayload {
  reason?: string | null;
}

export interface RetryFlaggedRedownloadPayload {
  library_id?: number;
}

export interface QueueMediaSample {
  media_id: number;
  filename: string;
  path: string;
  requested_at: string | null;
  started_at: string | null;
  error: string | null;
}

export interface WorkerQueueStatus {
  pending: number;
  in_progress: number;
  failed: number;
  oldest_pending: QueueMediaSample | null;
  oldest_in_progress: QueueMediaSample | null;
  failed_samples: QueueMediaSample[];
}

export interface RedownloadQueueStatus {
  flagged: number;
  recent_samples: QueueMediaSample[];
}

export interface AdminQueueStatus {
  probe_worker_enabled: boolean;
  preview_worker_enabled: boolean;
  probe: WorkerQueueStatus;
  preview: WorkerQueueStatus;
  redownload: RedownloadQueueStatus;
}



export type JobStatus = "queued" | "running" | "completed" | "failed";

export interface JobResultSummary {
  summary?: {
    library_id?: number;
    discovered?: number;
    created?: number;
    updated?: number;
    skipped?: number;
    tagged?: number;
    moved?: number;
    copied?: number;
    failed?: number;
    missing?: number;
    renamed?: number;
    kept_destination?: number;
    skipped?: number;
    queued_probe?: number;
    queued_preview?: number;
    cleared_redownload?: number;
    still_missing?: number;
    total_flagged?: number;
  };
}

export interface Job {
  id: number;
  type: string;
  status: JobStatus;
  progress: number;
  total: number;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  result: JobResultSummary | null;
}

export async function fetchMedia(params: MediaListParams = {}): Promise<MediaPage> {
  const { data } = await api.get<MediaPage>("/media/", { params });
  return data;
}

export async function updateMedia(mediaId: number, payload: MediaUpdatePayload): Promise<MediaItem> {
  const { data } = await api.patch<MediaItem>(`/media/${mediaId}`, payload);
  return data;
}

export async function toggleMediaTag(
  mediaId: number,
  payload: ToggleMediaTagPayload,
): Promise<MediaItem> {
  const { data } = await api.post<MediaItem>(`/media/${mediaId}/tags/toggle`, payload);
  return data;
}

export async function flagMediaForRedownload(
  mediaId: number,
  payload: MediaRedownloadPayload = {},
): Promise<MediaItem> {
  const { data } = await api.post<MediaItem>(`/media/${mediaId}/redownload`, payload);
  return data;
}

export async function clearMediaRedownload(mediaId: number): Promise<MediaItem> {
  const { data } = await api.delete<MediaItem>(`/media/${mediaId}/redownload`);
  return data;
}

export async function fetchMediaFacets(libraryId?: number): Promise<MediaFacets> {
  const params = libraryId != null ? { library_id: libraryId } : undefined;
  const { data } = await api.get<MediaFacets>("/media/facets", { params });
  return data;
}

export async function fetchLibraries(): Promise<Library[]> {
  const { data } = await api.get<Library[]>("/libraries/");
  return data;
}

export async function fetchTags(search?: string): Promise<TagSummary[]> {
  const params = search?.trim() ? { search: search.trim() } : undefined;
  const { data } = await api.get<TagSummary[]>("/tags/", { params });
  return data;
}

export async function createTag(payload: TagCreatePayload): Promise<TagSummary> {
  const { data } = await api.post<TagSummary>("/tags/", payload);
  return data;
}

export async function updateTag(tagId: number, payload: TagUpdatePayload): Promise<TagSummary> {
  const { data } = await api.patch<TagSummary>(`/tags/${tagId}`, payload);
  return data;
}

export async function deleteTag(tagId: number): Promise<void> {
  await api.delete(`/tags/${tagId}`);
}

export async function createLibrary(payload: LibraryCreatePayload): Promise<Library> {
  const { data } = await api.post<Library>("/libraries/", payload);
  return data;
}

export async function updateLibrary(
  libraryId: number,
  payload: LibraryUpdatePayload,
): Promise<Library> {
  const { data } = await api.patch<Library>(`/libraries/${libraryId}`, payload);
  return data;
}

export async function deleteLibrary(libraryId: number): Promise<void> {
  await api.delete(`/libraries/${libraryId}`);
}

export async function resetDatabase(): Promise<void> {
  await api.post("/admin/reset-db");
}

export async function triggerScan(
  libraryId: number,
  payload: ScanRequestBody = {},
): Promise<Job> {
  const { data } = await api.post<Job>(`/libraries/${libraryId}/scan`, payload);
  return data;
}

export async function cleanMissing(
  libraryId: number,
  payload: { check_all?: boolean } = {},
): Promise<Job> {
  const { data } = await api.post<Job>(`/libraries/${libraryId}/clean-missing`, payload);
  return data;
}

export async function importLibraryFolder(
  libraryId: number,
  payload: LibraryImportPayload,
): Promise<Job> {
  const { data } = await api.post<Job>(`/libraries/${libraryId}/import-folder`, payload);
  return data;
}

export async function migrateLibrary(
  libraryId: number,
  payload: LibraryMigratePayload,
): Promise<Job> {
  const { data } = await api.post<Job>(`/libraries/${libraryId}/migrate`, payload);
  return data;
}

export async function previewImportConflicts(
  libraryId: number,
  payload: LibraryImportPreviewPayload,
): Promise<ConflictPreviewResponse> {
  const { data } = await api.post<ConflictPreviewResponse>(
    `/libraries/${libraryId}/import-preview`,
    payload,
  );
  return data;
}

export async function previewMigrateConflicts(
  libraryId: number,
  payload: LibraryMigratePreviewPayload,
): Promise<ConflictPreviewResponse> {
  const { data } = await api.post<ConflictPreviewResponse>(
    `/libraries/${libraryId}/migrate-preview`,
    payload,
  );
  return data;
}

export async function trashDislikedMedia(libraryId: number): Promise<TrashDislikedSummary> {
  const { data } = await api.post<TrashDislikedSummary>(`/libraries/${libraryId}/trash-disliked`);
  return data;
}

export async function rerollShuffleKeys(
  payload: ShuffleRerollRequest,
): Promise<ShuffleRerollResponse> {
  const { data } = await api.post<ShuffleRerollResponse>("/media/shuffle/reroll", payload);
  return data;
}

export async function retryFlaggedRedownload(
  payload: RetryFlaggedRedownloadPayload = {},
): Promise<Job> {
  const { data } = await api.post<Job>("/media/redownload/retry", payload);
  return data;
}

export async function fetchQueueStatus(): Promise<AdminQueueStatus> {
  const { data } = await api.get<AdminQueueStatus>("/admin/queue-status");
  return data;
}

export async function getJob(jobId: number): Promise<Job> {
  const { data } = await api.get<Job>(`/jobs/${jobId}`);
  return data;
}

