import { afterEach, describe, expect, it, vi } from 'vitest';

import { ApiError, api, errorMessage } from '../src/lib/api';
import {
  formatBitrate,
  formatBytes,
  formatDuration,
  formatRelative,
  jobElapsed,
} from '../src/lib/format';
import { MAX_UPLOAD_BYTES, validateFile } from '../src/lib/upload';

describe('validateFile', () => {
  const file = (name: string, type: string, size = 10) =>
    Object.defineProperty(new File(['x'], name, { type }), 'size', { value: size });

  it('accepts common video types, including by extension', () => {
    expect(validateFile(file('a.mp4', 'video/mp4'))).toBeNull();
    expect(validateFile(file('a.mkv', ''))).toBeNull();
    expect(validateFile(file('a.MOV', 'application/octet-stream'))).toBeNull();
  });
  it('rejects other types, empty and oversized files', () => {
    expect(validateFile(file('a.txt', 'text/plain'))).toMatch(/not a supported/);
    expect(validateFile(file('a.mp4', 'video/mp4', 0))).toMatch(/empty/);
    expect(validateFile(file('a.mp4', 'video/mp4', MAX_UPLOAD_BYTES + 1))).toMatch(/limit is 2 GB/);
  });
});

describe('format helpers', () => {
  it('formats sizes, durations and bitrates', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.0 MB');
    expect(formatBytes(null)).toBe('—');
    expect(formatDuration(61)).toBe('1:01');
    expect(formatDuration(3725)).toBe('1:02:05');
    expect(formatDuration(undefined)).toBe('—');
    expect(formatBitrate(800_000)).toBe('800 kbps');
    expect(formatBitrate(5_350_000)).toBe('5.35 Mbps');
    expect(formatBitrate(0)).toBe('—');
  });
  it('formats relative time and elapsed job time', () => {
    const now = Date.parse('2026-01-01T12:00:00Z');
    expect(formatRelative('2026-01-01T11:59:30Z', now)).toBe('just now');
    expect(formatRelative('2026-01-01T11:00:00Z', now)).toBe('1h ago');
    expect(jobElapsed('2026-01-01T11:59:00Z', '2026-01-01T11:59:45Z')).toBe(45);
    expect(jobElapsed(null, null)).toBeNull();
  });
});

describe('api client', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('unwraps the backend error envelope', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              error: { code: 'not_found', message: 'Video x not found', details: null },
            }),
            { status: 404 },
          ),
      ),
    );
    const err = await api.getVideo('x').catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 404, code: 'not_found', message: 'Video x not found' });
    expect(errorMessage(err)).toBe('Video x not found');
  });

  it('reports network failures clearly', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))),
    );
    await expect(api.listVideos()).rejects.toMatchObject({ code: 'network_error' });
  });

  it('builds query strings and JSON bodies', async () => {
    const fetchMock = vi.fn(
      async (_url: string, _init?: RequestInit) =>
        new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 }),
    );
    vi.stubGlobal('fetch', fetchMock);
    await api.listJobs({ status: 'FAILED', limit: 5, video_id: undefined });
    expect(fetchMock.mock.calls[0]![0]).toBe('/api/v1/jobs?status=FAILED&limit=5');
    await api.createJob('v1', { segment_duration: 6 });
    const init = fetchMock.mock.calls[1]![1]!;
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body as string)).toEqual({ video_id: 'v1', segment_duration: 6 });
  });

  it('handles 204 responses', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(null, { status: 204 })),
    );
    await expect(api.deleteVideo('x')).resolves.toBeUndefined();
  });
});
