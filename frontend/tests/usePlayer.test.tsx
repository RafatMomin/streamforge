import { act, render, screen } from '@testing-library/react';
import { useRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { Emitter } from '../src/player/emitter';
import type { PlayerAdapter, PlayerStats, Protocol, QualityLevel } from '../src/player/types';
import { usePlayer, type CreateAdapterFn } from '../src/player/usePlayer';

const LEVELS: QualityLevel[] = [
  { index: 1, width: 1280, height: 720, bitrate: 2_800_000, label: '720p' },
  { index: 0, width: 640, height: 360, bitrate: 800_000, label: '360p' },
];

class FakeAdapter implements PlayerAdapter {
  engine = 'hls.js' as const;
  protocol: Protocol = 'hls';
  emitter = new Emitter();
  auto = true;
  level = 1;
  destroyed = false;
  load = vi.fn(async () => {
    this.emitter.emit('levels', LEVELS);
  });
  levels = () => LEVELS;
  setLevel = vi.fn((i: number) => {
    this.auto = false;
    this.level = i;
  });
  setAuto = vi.fn(() => {
    this.auto = true;
  });
  isAuto = () => this.auto;
  stats = (): PlayerStats => ({
    engine: 'hls.js',
    protocol: 'hls',
    auto: this.auto,
    currentLevel: this.level,
    downloadLevel: this.level,
    currentBitrate: this.level === 1 ? 2_800_000 : 800_000,
    bandwidthEstimate: 6_000_000,
    bufferLength: 8,
    droppedFrames: 0,
    totalFrames: 100,
    switches: 0,
    stalls: 0,
    lastSegment: null,
    resolution: this.level === 1 ? '1280x720' : '640x360',
  });
  on: PlayerAdapter['on'] = (e, cb) => this.emitter.on(e, cb);
  destroy = () => {
    this.destroyed = true;
  };
}

let adapter: FakeAdapter;
const create: CreateAdapterFn = vi.fn(async () => adapter);

function Probe({ url }: { url: string | null }) {
  const ref = useRef<HTMLVideoElement>(null);
  const p = usePlayer(ref, url, 'hls', create);
  return (
    <div>
      <video ref={ref} />
      <span data-testid="levels">{p.levels.map((l) => l.label).join(',')}</span>
      <span data-testid="auto">{String(p.auto)}</span>
      <span data-testid="points">{p.timeline.length}</span>
      <span data-testid="switches">{p.switches.map((s) => s.height).join(',')}</span>
      <span data-testid="error">{p.error ?? ''}</span>
      <button onClick={() => p.setLevel(0)}>lock</button>
      <button onClick={() => p.setAuto()}>auto</button>
    </div>
  );
}

describe('usePlayer', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    adapter = new FakeAdapter();
  });
  afterEach(() => vi.useRealTimers());

  it('loads, sorts levels, samples a timeline and records switches', async () => {
    render(<Probe url="/m.m3u8" />);
    await act(async () => {});
    expect(adapter.load).toHaveBeenCalledWith('/m.m3u8');
    expect(screen.getByTestId('levels')).toHaveTextContent('360p,720p');

    await act(async () => vi.advanceTimersByTime(1600));
    expect(Number(screen.getByTestId('points').textContent)).toBe(3);
    expect(window.__streamforge?.state().timeline.at(-1)).toMatchObject({
      bitrateKbps: 2800,
      height: 720,
      bufferSec: 8,
      bandwidthKbps: 6000,
    });

    act(() => adapter.emitter.emit('levelSwitched', 0));
    expect(screen.getByTestId('switches')).toHaveTextContent('360');
  });

  it('setLevel / setAuto are forwarded to the adapter', async () => {
    render(<Probe url="/m.m3u8" />);
    await act(async () => {});
    await act(async () => screen.getByText('lock').click());
    expect(adapter.setLevel).toHaveBeenCalledWith(0);
    expect(screen.getByTestId('auto')).toHaveTextContent('false');
    await act(async () => screen.getByText('auto').click());
    expect(adapter.setAuto).toHaveBeenCalled();
    expect(screen.getByTestId('auto')).toHaveTextContent('true');
  });

  it('surfaces fatal errors but not recoverable ones', async () => {
    render(<Probe url="/m.m3u8" />);
    await act(async () => {});
    act(() => adapter.emitter.emit('error', 'network', 'retrying', true));
    expect(screen.getByTestId('error')).toHaveTextContent('');
    act(() => adapter.emitter.emit('error', 'fatal', 'Playback failed: boom', false));
    expect(screen.getByTestId('error')).toHaveTextContent('Playback failed: boom');
  });

  it('destroys the adapter on unmount and stops sampling', async () => {
    const { unmount } = render(<Probe url="/m.m3u8" />);
    await act(async () => {});
    unmount();
    expect(adapter.destroyed).toBe(true);
    expect(window.__streamforge).toBeUndefined();
  });

  it('does nothing without a URL', async () => {
    render(<Probe url={null} />);
    await act(async () => {});
    expect(create).not.toHaveBeenCalledWith('hls', expect.anything(), expect.anything());
    expect(adapter.load).not.toHaveBeenCalled();
  });
});
