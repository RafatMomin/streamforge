// Mirrors backend/app/schemas. Keep in sync with the OpenAPI spec at /api/v1/docs.

export type JobStatus =
  | 'QUEUED'
  | 'PROBING'
  | 'TRANSCODING'
  | 'PACKAGING'
  | 'UPLOADING'
  | 'READY'
  | 'FAILED'
  | 'CANCELLED';

export type VideoStatus = 'UPLOADING' | 'UPLOADED' | 'PROCESSING' | 'READY' | 'FAILED';

export const ACTIVE_JOB_STATES: readonly JobStatus[] = [
  'QUEUED',
  'PROBING',
  'TRANSCODING',
  'PACKAGING',
  'UPLOADING',
];
export const TERMINAL_JOB_STATES: readonly JobStatus[] = ['READY', 'FAILED', 'CANCELLED'];

export interface Rendition {
  name: string;
  width: number;
  height: number;
  video_bitrate: number;
  audio_bitrate: number;
  codec: string;
  segment_count: number;
}

export interface JobMetrics {
  encode_seconds?: number;
  total_seconds?: number;
  encode_speed_x_realtime?: number | null;
  renditions?: string[];
  segments?: number;
  output_bytes?: number;
  [key: string]: unknown;
}

export interface Job {
  id: string;
  video_id: string;
  status: JobStatus;
  progress: number;
  current_stage: string | null;
  error_message: string | null;
  retry_count: number;
  requested_renditions: string[] | null;
  segment_duration: number;
  metrics: JobMetrics | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface Video {
  id: string;
  title: string;
  original_filename: string;
  content_type: string;
  size_bytes: number | null;
  status: VideoStatus;
  duration_seconds: number | null;
  source_width: number | null;
  source_height: number | null;
  source_fps: number | null;
  source_codec: string | null;
  thumbnail_url: string | null;
  poster_url: string | null;
  sprite_url: string | null;
  hls_url: string | null;
  dash_url: string | null;
  renditions: Rendition[];
  latest_job: Job | null;
  created_at: string;
  updated_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface PresignResponse {
  video_id: string;
  key: string;
  upload_id: string;
  part_size: number;
  parts: { part_number: number; url: string }[];
}

export interface NetworkPreset {
  id: string;
  label: string;
  kbps: number | null;
  latency_ms: number;
}

export interface NetworkProfile {
  enabled: boolean;
  active: string;
  presets: NetworkPreset[];
}

export interface ApiErrorBody {
  error: { code: string; message: string; details: unknown };
}
