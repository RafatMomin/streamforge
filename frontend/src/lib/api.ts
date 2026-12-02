import type {
  ApiErrorBody,
  Job,
  JobStatus,
  NetworkProfile,
  Page,
  PresignResponse,
  Video,
} from './types';

export const API_BASE = '/api/v1';

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly details?: unknown,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(API_BASE + path, {
      ...init,
      headers: {
        Accept: 'application/json',
        ...(init?.body && !(init.body instanceof FormData)
          ? { 'Content-Type': 'application/json' }
          : {}),
        ...init?.headers,
      },
    });
  } catch {
    throw new ApiError(0, 'network_error', 'Could not reach the API. Is the backend running?');
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  const data: unknown = text ? safeJson(text) : undefined;
  if (!res.ok) {
    const body = data as Partial<ApiErrorBody> | undefined;
    throw new ApiError(
      res.status,
      body?.error?.code ?? 'http_error',
      body?.error?.message ?? `Request failed (${res.status})`,
      body?.error?.details,
    );
  }
  return data as T;
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

function qs(params: Record<string, string | number | undefined | null>): string {
  const entries = Object.entries(params).filter(
    ([, v]) => v !== undefined && v !== null && v !== '',
  );
  return entries.length
    ? '?' + new URLSearchParams(entries.map(([k, v]) => [k, String(v)])).toString()
    : '';
}

export const api = {
  listVideos: (params: { limit?: number; offset?: number; status?: string } = {}) =>
    request<Page<Video>>(`/videos${qs(params)}`),
  getVideo: (id: string) => request<Video>(`/videos/${id}`),
  deleteVideo: (id: string) => request<void>(`/videos/${id}`, { method: 'DELETE' }),

  presign: (body: { filename: string; content_type: string; size_bytes: number; title?: string }) =>
    request<PresignResponse>('/videos/upload/presign', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  completeUpload: (video_id: string, parts: { part_number: number; etag: string }[]) =>
    request<Video>('/videos/upload/complete', {
      method: 'POST',
      body: JSON.stringify({ video_id, parts }),
    }),

  createJob: (video_id: string, opts: { renditions?: string[]; segment_duration?: number } = {}) =>
    request<Job>('/jobs', { method: 'POST', body: JSON.stringify({ video_id, ...opts }) }),
  getJob: (id: string) => request<Job>(`/jobs/${id}`),
  listJobs: (
    params: { limit?: number; offset?: number; status?: JobStatus; video_id?: string } = {},
  ) => request<Page<Job>>(`/jobs${qs(params)}`),
  retryJob: (id: string) => request<Job>(`/jobs/${id}/retry`, { method: 'POST' }),
  cancelJob: (id: string) => request<Job>(`/jobs/${id}/cancel`, { method: 'POST' }),
  jobEventsUrl: (id: string) => `${API_BASE}/jobs/${id}/events`,

  getNetwork: () => request<NetworkProfile>('/network/profile'),
  setNetwork: (preset: string) =>
    request<NetworkProfile>('/network/profile', {
      method: 'PUT',
      body: JSON.stringify({ preset }),
    }),
};

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return 'Something went wrong';
}
