import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { Job, Video } from '../src/lib/types';

const uploadVideo = vi.fn();
const createJob = vi.fn();
const retryJob = vi.fn();
const getJob = vi.fn();

vi.mock('../src/lib/upload', async (orig) => ({
  ...(await orig<typeof import('../src/lib/upload')>()),
  uploadVideo: (...args: unknown[]) => uploadVideo(...args),
}));
vi.mock('../src/lib/api', async (orig) => {
  const real = await orig<typeof import('../src/lib/api')>();
  return {
    ...real,
    api: {
      ...real.api,
      createJob: (...a: unknown[]) => createJob(...a),
      retryJob: (...a: unknown[]) => retryJob(...a),
      getJob: (...a: unknown[]) => getJob(...a),
    },
  };
});

const { UploadPage } = await import('../src/pages/UploadPage');
const { ApiError } = await import('../src/lib/api');

function job(overrides: Partial<Job> = {}): Job {
  return {
    id: 'job-1',
    video_id: 'vid-1',
    status: 'TRANSCODING',
    progress: 42,
    current_stage: 'transcoding',
    error_message: null,
    retry_count: 0,
    requested_renditions: null,
    segment_duration: 4,
    metrics: null,
    started_at: null,
    finished_at: null,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    ...overrides,
  };
}

function renderPage(path = '/upload') {
  return render(
    <MemoryRouter
      initialEntries={[path]}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <UploadPage />
    </MemoryRouter>,
  );
}

const mp4 = () => new File([new Uint8Array(2048)], 'holiday.mp4', { type: 'video/mp4' });

describe('UploadPage', () => {
  beforeEach(() => {
    // Force the polling transport (jsdom has no EventSource).
    vi.stubGlobal('EventSource', undefined);
    [uploadVideo, createJob, retryJob, getJob].forEach((m) => m.mockReset());
  });
  afterEach(() => vi.unstubAllGlobals());

  it('rejects unsupported files client-side', async () => {
    renderPage();
    const bad = new File(['hello'], 'notes.txt', { type: 'text/plain' });
    await userEvent.upload(screen.getByTestId('file-input'), bad, { applyAccept: false });
    expect(screen.getByRole('alert')).toHaveTextContent('not a supported video type');
    expect(screen.getByRole('button', { name: /upload & transcode/i })).toBeDisabled();
  });

  it('uploads, submits a job and shows live progress until ready', async () => {
    uploadVideo.mockImplementation(async (_f, _t, onProgress: (n: number) => void) => {
      onProgress(0.5);
      return { id: 'vid-1' } as Video;
    });
    createJob.mockResolvedValue(job({ status: 'QUEUED', progress: 0 }));
    getJob.mockResolvedValueOnce(job({ status: 'TRANSCODING', progress: 55 })).mockResolvedValue(
      job({
        status: 'READY',
        progress: 100,
        metrics: { encode_seconds: 12.3, encode_speed_x_realtime: 4.9 },
      }),
    );

    renderPage();
    await userEvent.upload(screen.getByTestId('file-input'), mp4());
    expect(screen.getByDisplayValue('holiday')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /upload & transcode/i }));

    expect(uploadVideo).toHaveBeenCalledWith(
      expect.any(File),
      'holiday',
      expect.any(Function),
      expect.any(AbortSignal),
    );
    expect(createJob).toHaveBeenCalledWith('vid-1');
    await screen.findByTestId('job-progress');
    await waitFor(() => expect(screen.getByText(/Ready to stream/)).toBeInTheDocument(), {
      timeout: 4000,
    });
    expect(screen.getByText(/encoded in 12.3s/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /watch now/i })).toHaveAttribute(
      'href',
      '/watch/vid-1',
    );
  });

  it('shows upload errors with a retry', async () => {
    uploadVideo.mockRejectedValueOnce(
      new ApiError(413, 'payload_too_large', 'File exceeds the maximum upload size'),
    );
    renderPage();
    await userEvent.upload(screen.getByTestId('file-input'), mp4());
    await userEvent.click(screen.getByRole('button', { name: /upload & transcode/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'File exceeds the maximum upload size',
    );
    expect(screen.getByRole('button', { name: /try again/i })).toBeInTheDocument();
  });

  it('shows a failed job error and lets the user retry it', async () => {
    getJob.mockResolvedValue(
      job({ status: 'FAILED', progress: 3, error_message: 'ffprobe could not read the file' }),
    );
    retryJob.mockResolvedValue(job({ status: 'QUEUED', progress: 0, retry_count: 1 }));
    renderPage('/upload?job=job-1');

    expect(await screen.findByText('ffprobe could not read the file')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /retry job/i }));
    expect(retryJob).toHaveBeenCalledWith('job-1');
  });
});
