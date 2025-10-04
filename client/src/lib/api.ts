import axios from "axios";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000/api";

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    "Content-Type": "application/json",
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

export interface ScanRequestBody {
  paths?: Array<{ path: string; recursive: boolean }>;
  tags?: string[];
  preference?: MediaPreference;
  persist_paths?: boolean;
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

export async function triggerScan(
  libraryId: number,
  payload: ScanRequestBody = {},
): Promise<Job> {
  const { data } = await api.post<Job>(`/libraries/${libraryId}/scan`, payload);
  return data;
}

export async function getJob(jobId: number): Promise<Job> {
  const { data } = await api.get<Job>(`/jobs/${jobId}`);
  return data;
}
