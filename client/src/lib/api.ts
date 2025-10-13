import axios from "axios";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000/api";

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

export type MediaPreference = "neutral" | "liked" | "disliked";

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
  preview_url: string;
  file_url: string;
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
  search?: string;
  page?: number;
  page_size?: number;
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
}

export interface TrashDislikedSummary {
  library_id: number;
  moved: number;
  skipped_missing: number;
  skipped_outside_library: number;
  skipped_already_trashed: number;
  failed: number;
  trash_directories: string[];
}



export type JobStatus = "queued" | "running" | "completed" | "failed";

export interface JobResultSummary {
  summary?: {
    library_id: number;
    discovered: number;
    created: number;
    updated: number;
    skipped: number;
    tagged: number;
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

export async function fetchMediaFacets(libraryId?: number): Promise<MediaFacets> {
  const params = libraryId != null ? { library_id: libraryId } : undefined;
  const { data } = await api.get<MediaFacets>("/media/facets", { params });
  return data;
}

export async function fetchLibraries(): Promise<Library[]> {
  const { data } = await api.get<Library[]>("/libraries/");
  return data;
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

export async function trashDislikedMedia(libraryId: number): Promise<TrashDislikedSummary> {
  const { data } = await api.post<TrashDislikedSummary>(`/libraries/${libraryId}/trash-disliked`);
  return data;
}

export async function getJob(jobId: number): Promise<Job> {
  const { data } = await api.get<Job>(`/jobs/${jobId}`);
  return data;
}

