import { API_BASE, ApiError, api } from './api';
import type { Video } from './types';

export const MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024;
/** Files above this go browser -> S3 storage directly via presigned multipart upload. */
export const PRESIGN_THRESHOLD_BYTES = 64 * 1024 * 1024;

export const ACCEPTED_TYPES = [
  'video/mp4',
  'video/quicktime',
  'video/x-matroska',
  'video/webm',
  'video/x-msvideo',
  'video/mpeg',
];
const ACCEPTED_EXT = ['.mp4', '.m4v', '.mov', '.mkv', '.webm', '.avi', '.mpeg', '.mpg'];

export function validateFile(file: File, maxBytes = MAX_UPLOAD_BYTES): string | null {
  const name = file.name.toLowerCase();
  const typeOk = ACCEPTED_TYPES.includes(file.type) || ACCEPTED_EXT.some((e) => name.endsWith(e));
  if (!typeOk) return `“${file.name}” is not a supported video type (MP4, MOV, MKV, WebM, AVI).`;
  if (file.size === 0) return 'The file is empty.';
  if (file.size > maxBytes)
    return `File is ${(file.size / 1024 ** 3).toFixed(2)} GB; the limit is ${(maxBytes / 1024 ** 3).toFixed(0)} GB.`;
  return null;
}

export type ProgressFn = (fraction: number) => void;

function xhr(
  method: string,
  url: string,
  body: XMLHttpRequestBodyInit,
  onProgress: ProgressFn,
  signal?: AbortSignal,
  headers: Record<string, string> = {},
): Promise<XMLHttpRequest> {
  return new Promise((resolve, reject) => {
    const req = new XMLHttpRequest();
    req.open(method, url);
    Object.entries(headers).forEach(([k, v]) => req.setRequestHeader(k, v));
    req.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    req.onload = () => {
      if (req.status >= 200 && req.status < 300) return resolve(req);
      let message = `Upload failed (${req.status})`;
      let code = 'http_error';
      try {
        const parsed = JSON.parse(req.responseText);
        message = parsed.error?.message ?? message;
        code = parsed.error?.code ?? code;
      } catch {
        /* non-JSON response (e.g. S3 XML) */
      }
      reject(new ApiError(req.status, code, message));
    };
    req.onerror = () => reject(new ApiError(0, 'network_error', 'Network error during upload'));
    req.onabort = () => reject(new ApiError(0, 'aborted', 'Upload cancelled'));
    signal?.addEventListener('abort', () => req.abort());
    req.send(body);
  });
}

async function directUpload(
  file: File,
  title: string,
  onProgress: ProgressFn,
  signal?: AbortSignal,
): Promise<Video> {
  const form = new FormData();
  form.append('file', file);
  if (title) form.append('title', title);
  const req = await xhr('POST', `${API_BASE}/videos/upload`, form, onProgress, signal);
  return JSON.parse(req.responseText) as Video;
}

async function presignedUpload(
  file: File,
  title: string,
  onProgress: ProgressFn,
  signal?: AbortSignal,
): Promise<Video> {
  const presign = await api.presign({
    filename: file.name,
    content_type: file.type || 'video/mp4',
    size_bytes: file.size,
    title: title || undefined,
  });
  const loaded = new Array<number>(presign.parts.length).fill(0);
  const report = () => onProgress(loaded.reduce((a, b) => a + b, 0) / file.size);
  const etags: { part_number: number; etag: string }[] = [];

  // Upload up to 4 parts concurrently.
  const queue = [...presign.parts];
  const worker = async () => {
    for (let part = queue.shift(); part; part = queue.shift()) {
      const idx = part.part_number - 1;
      const start = idx * presign.part_size;
      const blob = file.slice(start, Math.min(start + presign.part_size, file.size));
      const req = await xhr(
        'PUT',
        part.url,
        blob,
        (f) => {
          loaded[idx] = f * blob.size;
          report();
        },
        signal,
      );
      const etag = req.getResponseHeader('ETag');
      if (!etag)
        throw new ApiError(0, 'cors', 'Storage did not expose the ETag header (check CORS)');
      etags.push({ part_number: part.part_number, etag });
    }
  };
  await Promise.all(Array.from({ length: Math.min(4, presign.parts.length) }, worker));
  return api.completeUpload(presign.video_id, etags);
}

export function uploadVideo(
  file: File,
  title: string,
  onProgress: ProgressFn,
  signal?: AbortSignal,
): Promise<Video> {
  return file.size > PRESIGN_THRESHOLD_BYTES
    ? presignedUpload(file, title, onProgress, signal)
    : directUpload(file, title, onProgress, signal);
}
