import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import type { Job, NetworkProfile, Page, Video } from '../src/lib/types';

const listVideos = vi.fn();
const listJobs = vi.fn();
const retryJob = vi.fn();
const cancelJob = vi.fn();
const getNetwork = vi.fn();
const setNetwork = vi.fn();

vi.mock('../src/lib/api', async (orig) => {
  const real = await orig<typeof import('../src/lib/api')>();
  return {
    ...real,
    api: {
      ...real.api,
      listVideos: (...a: unknown[]) => listVideos(...a),
      listJobs: (...a: unknown[]) => listJobs(...a),
      retryJob: (...a: unknown[]) => retryJob(...a),
      cancelJob: (...a: unknown[]) => cancelJob(...a),
      getNetwork: (...a: unknown[]) => getNetwork(...a),
      setNetwork: (...a: unknown[]) => setNetwork(...a),
    },
  };
});

const { LibraryPage } = await import('../src/pages/LibraryPage');
const { JobsPage } = await import('../src/pages/JobsPage');
const { NetworkPanel } = await import('../src/components/player/NetworkPanel');
const { StatsPanel } = await import('../src/components/player/StatsPanel');
const { ApiError } = await import('../src/lib/api');

const now = new Date().toISOString();
const page = <T,>(items: T[]): Page<T> => ({ items, total: items.length, limit: 50, offset: 0 });

function job(o: Partial<Job> = {}): Job {
  return {
    id: 'aaaaaaaa-0000-0000-0000-000000000000',
    video_id: 'v1',
    status: 'READY',
    progress: 100,
    current_stage: 'ready',
    error_message: null,
    retry_count: 0,
    requested_renditions: null,
    segment_duration: 4,
    metrics: null,
    started_at: now,
    finished_at: now,
    created_at: now,
    updated_at: now,
    ...o,
  };
}

function video(o: Partial<Video> = {}): Video {
  return {
    id: 'v1',
    title: 'Holiday',
    original_filename: 'holiday.mp4',
    content_type: 'video/mp4',
    size_bytes: 1000,
    status: 'READY',
    duration_seconds: 61,
    source_width: 1920,
    source_height: 1080,
    source_fps: 30,
    source_codec: 'h264',
    thumbnail_url: '/media/t.jpg',
    poster_url: null,
    sprite_url: null,
    hls_url: '/media/master.m3u8',
    dash_url: '/media/manifest.mpd',
    renditions: [
      {
        name: '360p',
        width: 640,
        height: 360,
        video_bitrate: 8e5,
        audio_bitrate: 96e3,
        codec: 'avc1',
        segment_count: 16,
      },
      {
        name: '1080p',
        width: 1920,
        height: 1080,
        video_bitrate: 5e6,
        audio_bitrate: 192e3,
        codec: 'avc1',
        segment_count: 16,
      },
    ],
    latest_job: job(),
    created_at: now,
    updated_at: now,
    ...o,
  };
}

const wrap = (ui: React.ReactNode) =>
  render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      {ui}
    </MemoryRouter>,
  );

beforeEach(() => {
  [listVideos, listJobs, retryJob, cancelJob, getNetwork, setNetwork].forEach((m) => m.mockReset());
});

describe('LibraryPage', () => {
  it('renders cards with duration, renditions and a link to the player', async () => {
    listVideos.mockResolvedValue(page([video()]));
    wrap(<LibraryPage />);
    expect(await screen.findByText('Holiday')).toBeInTheDocument();
    expect(screen.getByText('1:01')).toBeInTheDocument();
    expect(screen.getByText('360p')).toBeInTheDocument();
    expect(screen.getByText('1080p')).toBeInTheDocument();
    expect(screen.getByTestId('video-card')).toHaveAttribute('href', '/watch/v1');
  });

  it('shows live progress for processing videos', async () => {
    listVideos.mockResolvedValue(
      page([
        video({
          status: 'PROCESSING',
          thumbnail_url: null,
          latest_job: job({ status: 'TRANSCODING', progress: 40 }),
        }),
      ]),
    );
    wrap(<LibraryPage />);
    expect(await screen.findByText(/transcoding · 40%/)).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '40');
  });

  it('has an empty state', async () => {
    listVideos.mockResolvedValue(page([]));
    wrap(<LibraryPage />);
    expect(await screen.findByText('No videos yet')).toBeInTheDocument();
  });

  it('shows errors with a retry', async () => {
    listVideos.mockRejectedValueOnce(new ApiError(0, 'network_error', 'Could not reach the API'));
    listVideos.mockResolvedValue(page([video()]));
    wrap(<LibraryPage />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the API');
    await userEvent.click(screen.getByRole('button', { name: /try again/i }));
    expect(await screen.findByText('Holiday')).toBeInTheDocument();
  });
});

describe('JobsPage', () => {
  it('lists jobs and offers cancel for active and retry for failed jobs', async () => {
    const active = job({
      id: 'bbbbbbbb-1',
      status: 'TRANSCODING',
      progress: 30,
      finished_at: null,
    });
    const failed = job({
      id: 'cccccccc-2',
      status: 'FAILED',
      error_message: 'ffprobe could not read\nmore',
    });
    listJobs.mockResolvedValue(page([active, failed]));
    cancelJob.mockResolvedValue({ ...active, status: 'CANCELLED' });
    retryJob.mockResolvedValue({ ...failed, status: 'QUEUED' });
    wrap(<JobsPage />);

    expect(await screen.findAllByTestId('job-row')).toHaveLength(2);
    expect(screen.getByText('ffprobe could not read')).toBeInTheDocument(); // first line only
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(cancelJob).toHaveBeenCalledWith('bbbbbbbb-1');
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(retryJob).toHaveBeenCalledWith('cccccccc-2');
  });

  it('filters by status', async () => {
    listJobs.mockResolvedValue(page([]));
    wrap(<JobsPage />);
    await screen.findByText('No jobs');
    await userEvent.click(screen.getByRole('button', { name: 'failed' }));
    await waitFor(() => expect(listJobs).toHaveBeenLastCalledWith({ limit: 50, status: 'FAILED' }));
  });

  it('surfaces action errors', async () => {
    listJobs.mockResolvedValue(page([job({ status: 'FAILED' })]));
    retryJob.mockRejectedValue(
      new ApiError(409, 'conflict', 'Another job for this video is already running'),
    );
    wrap(<JobsPage />);
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('already running');
  });
});

describe('NetworkPanel', () => {
  const profile = (active: string): NetworkProfile => ({
    enabled: true,
    active,
    presets: [
      { id: 'unthrottled', label: 'Unthrottled', kbps: null, latency_ms: 0 },
      { id: '3g', label: '3G (~1.5 Mbps)', kbps: 1500, latency_ms: 100 },
    ],
  });

  it('applies a preset and reflects the active one', async () => {
    getNetwork.mockResolvedValue(profile('unthrottled'));
    setNetwork.mockResolvedValue(profile('3g'));
    render(<NetworkPanel />);
    expect(await screen.findByTestId('net-unthrottled')).toHaveAttribute('aria-checked', 'true');
    await userEvent.click(screen.getByTestId('net-3g'));
    expect(setNetwork).toHaveBeenCalledWith('3g');
    expect(await screen.findByTestId('net-3g')).toHaveAttribute('aria-checked', 'true');
  });

  it('explains when the feature is disabled or unreachable', async () => {
    getNetwork.mockResolvedValueOnce({ ...profile('unthrottled'), enabled: false });
    const { unmount } = render(<NetworkPanel />);
    expect(await screen.findByText(/Disabled/)).toBeInTheDocument();
    unmount();
    getNetwork.mockRejectedValueOnce(
      new ApiError(503, 'service_unavailable', 'Toxiproxy unreachable'),
    );
    render(<NetworkPanel />);
    expect(await screen.findByText(/Unavailable: Toxiproxy unreachable/)).toBeInTheDocument();
  });
});

describe('StatsPanel', () => {
  it('shows a placeholder before playback, then the stats', () => {
    const { rerender } = render(<StatsPanel stats={null} />);
    expect(screen.getByText('Waiting for playback…')).toBeInTheDocument();
    rerender(
      <StatsPanel
        downloadingLabel="360p"
        stats={{
          engine: 'dash.js',
          protocol: 'dash',
          auto: false,
          currentLevel: 1,
          downloadLevel: 0,
          currentBitrate: 2_800_000,
          bandwidthEstimate: 6_400_000,
          bufferLength: 12.34,
          droppedFrames: 2,
          totalFrames: 900,
          switches: 3,
          stalls: 1,
          lastSegment: 'http://x/videos/1/cmaf/chunk-1-00007.m4s',
          resolution: '1280x720',
        }}
      />,
    );
    const panel = screen.getByTestId('stats-panel');
    expect(panel).toHaveTextContent('DASH (dash.js)');
    expect(panel).toHaveTextContent('Manual lock');
    expect(panel).toHaveTextContent('1280x720');
    expect(panel).toHaveTextContent('2.80 Mbps');
    expect(panel).toHaveTextContent('6.40 Mbps');
    expect(panel).toHaveTextContent('12.3 s');
    expect(panel).toHaveTextContent('chunk-1-00007.m4s');
  });
});
