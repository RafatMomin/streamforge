import { beforeEach, describe, expect, it, vi } from 'vitest';

// ---------------------------------------------------------------- hls.js mock
type Handler = (event: string, data: unknown) => void;

class FakeHls {
  static Events = {
    MANIFEST_PARSED: 'hlsManifestParsed',
    LEVEL_SWITCHING: 'hlsLevelSwitching',
    FRAG_CHANGED: 'hlsFragChanged',
    FRAG_LOADED: 'hlsFragLoaded',
    ERROR: 'hlsError',
  };
  static ErrorTypes = { NETWORK_ERROR: 'networkError', MEDIA_ERROR: 'mediaError' };
  static instances: FakeHls[] = [];
  static isSupported = () => true;

  handlers = new Map<string, Handler[]>();
  levels = [
    { width: 640, height: 360, bitrate: 952_000, averageBitrate: 896_000 },
    { width: 1280, height: 720, bitrate: 3_124_000, averageBitrate: 2_928_000 },
  ];
  currentLevel = -1;
  nextLevel = -1;
  bandwidthEstimate = 4_200_000;
  attachMedia = vi.fn();
  loadSource = vi.fn();
  startLoad = vi.fn();
  recoverMediaError = vi.fn();
  destroy = vi.fn();

  constructor(public config: unknown) {
    FakeHls.instances.push(this);
  }
  get autoLevelEnabled() {
    return this.currentLevel === -1;
  }
  on(event: string, cb: Handler) {
    this.handlers.set(event, [...(this.handlers.get(event) ?? []), cb]);
  }
  fire(event: string, data: unknown = {}) {
    this.handlers.get(event)?.forEach((cb) => cb(event, data));
  }
}

vi.mock('hls.js', () => ({ default: FakeHls }));

// ---------------------------------------------------------------- dash.js mock
const dashEvents = {
  STREAM_INITIALIZED: 'streamInitialized',
  QUALITY_CHANGE_RENDERED: 'qualityChangeRendered',
  FRAGMENT_LOADING_COMPLETED: 'fragmentLoadingCompleted',
  ERROR: 'error',
  QUALITY_CHANGE_REQUESTED: 'qualityChangeRequested',
};

class FakeDashPlayer {
  handlers = new Map<string, ((e: unknown) => void)[]>();
  settings: unknown[] = [];
  initialize = vi.fn();
  setQualityFor = vi.fn();
  reset = vi.fn();
  updateSettings(s: unknown) {
    this.settings.push(s);
  }
  on(event: string, cb: (e: unknown) => void) {
    this.handlers.set(event, [...(this.handlers.get(event) ?? []), cb]);
  }
  fire(event: string, data: unknown) {
    this.handlers.get(event)?.forEach((cb) => cb(data));
  }
  getBitrateInfoListFor() {
    return [
      { qualityIndex: 0, width: 640, height: 360, bitrate: 800_000 },
      { qualityIndex: 1, width: 1920, height: 1080, bitrate: 5_000_000 },
    ];
  }
  getAverageThroughput() {
    return 3500; // kbps
  }
}

let dashPlayer: FakeDashPlayer;
vi.mock('dashjs', () => {
  const MediaPlayer = Object.assign(() => ({ create: () => dashPlayer }), { events: dashEvents });
  return { MediaPlayer };
});

const { HlsJsAdapter } = await import('../src/player/hlsAdapter');
const { DashJsAdapter } = await import('../src/player/dashAdapter');

function makeVideo(): HTMLVideoElement {
  const v = document.createElement('video');
  Object.defineProperty(v, 'buffered', {
    value: { length: 1, start: () => 0, end: () => 12.5 },
  });
  Object.defineProperty(v, 'currentTime', { value: 2, writable: true });
  (v as unknown as { getVideoPlaybackQuality: () => unknown }).getVideoPlaybackQuality = () => ({
    droppedVideoFrames: 3,
    totalVideoFrames: 300,
  });
  return v;
}

describe('HlsJsAdapter', () => {
  beforeEach(() => {
    FakeHls.instances = [];
  });

  it('loads the source and exposes levels in a common shape', async () => {
    const adapter = new HlsJsAdapter(makeVideo());
    const hls = FakeHls.instances[0]!;
    const onLevels = vi.fn();
    adapter.on('levels', onLevels);
    await adapter.load('/media/master.m3u8');
    expect(hls.attachMedia).toHaveBeenCalled();
    expect(hls.loadSource).toHaveBeenCalledWith('/media/master.m3u8');
    hls.fire(FakeHls.Events.MANIFEST_PARSED);
    expect(onLevels).toHaveBeenCalledWith([
      { index: 0, width: 640, height: 360, bitrate: 896_000, label: '360p' },
      { index: 1, width: 1280, height: 720, bitrate: 2_928_000, label: '720p' },
    ]);
  });

  it('setLevel locks, setAuto re-enables ABR', () => {
    const adapter = new HlsJsAdapter(makeVideo());
    const hls = FakeHls.instances[0]!;
    expect(adapter.isAuto()).toBe(true);
    adapter.setLevel(1);
    expect(hls.currentLevel).toBe(1);
    expect(adapter.isAuto()).toBe(false);
    adapter.setAuto();
    expect(hls.currentLevel).toBe(-1);
    expect(adapter.isAuto()).toBe(true);
  });

  it('separates the ABR download decision from the rendered level', () => {
    const adapter = new HlsJsAdapter(makeVideo());
    const hls = FakeHls.instances[0]!;
    const switched = vi.fn();
    adapter.on('levelSwitched', switched);
    hls.fire(FakeHls.Events.FRAG_CHANGED, { frag: { type: 'main', level: 1 } });
    hls.fire(FakeHls.Events.LEVEL_SWITCHING, { level: 0 }); // decided to download 360p...
    expect(adapter.stats()).toMatchObject({ downloadLevel: 0, currentLevel: 1 }); // ...still showing 720p
    expect(switched).toHaveBeenCalledTimes(1);
    hls.fire(FakeHls.Events.FRAG_CHANGED, { frag: { type: 'main', level: 0 } }); // now rendering 360p
    hls.fire(FakeHls.Events.FRAG_CHANGED, { frag: { type: 'main', level: 0 } }); // same level: no-op
    hls.fire(FakeHls.Events.FRAG_CHANGED, { frag: { type: 'audio', level: 1 } }); // ignored
    hls.fire(FakeHls.Events.FRAG_LOADED, {
      frag: { type: 'main', url: 'http://x/chunk-0-00002.m4s' },
    });
    expect(switched).toHaveBeenLastCalledWith(0);

    const stats = adapter.stats();
    expect(stats).toMatchObject({
      engine: 'hls.js',
      protocol: 'hls',
      currentLevel: 0,
      downloadLevel: 0,
      currentBitrate: 896_000,
      bandwidthEstimate: 4_200_000,
      bufferLength: 10.5,
      droppedFrames: 3,
      totalFrames: 300,
      switches: 1, // the first FRAG_CHANGED is the initial pick, not a switch
      resolution: '640x360',
      lastSegment: 'http://x/chunk-0-00002.m4s',
    });
  });

  it('recovers from network and media errors, gives up on others', () => {
    const adapter = new HlsJsAdapter(makeVideo());
    const hls = FakeHls.instances[0]!;
    const onError = vi.fn();
    adapter.on('error', onError);

    hls.fire(FakeHls.Events.ERROR, { fatal: false, type: 'networkError' });
    expect(onError).not.toHaveBeenCalled();

    hls.fire(FakeHls.Events.ERROR, { fatal: true, type: 'networkError', details: 'fragLoadError' });
    expect(hls.startLoad).toHaveBeenCalled();
    expect(onError).toHaveBeenLastCalledWith('network', expect.any(String), true);

    hls.fire(FakeHls.Events.ERROR, { fatal: true, type: 'mediaError', details: 'bufferStalled' });
    expect(hls.recoverMediaError).toHaveBeenCalled();

    hls.fire(FakeHls.Events.ERROR, { fatal: true, type: 'otherError', details: 'internal' });
    expect(onError).toHaveBeenLastCalledWith('fatal', 'Playback failed: internal', false);
    expect(hls.destroy).toHaveBeenCalled();
  });

  it('counts stalls only after playback started and cleans up on destroy', () => {
    const video = makeVideo();
    const adapter = new HlsJsAdapter(video);
    const onStall = vi.fn();
    adapter.on('stall', onStall);
    video.dispatchEvent(new Event('waiting'));
    expect(adapter.stats().stalls).toBe(1);
    adapter.destroy();
    video.dispatchEvent(new Event('waiting'));
    expect(onStall).toHaveBeenCalledTimes(1);
    expect(FakeHls.instances[0]!.destroy).toHaveBeenCalled();
  });
});

describe('DashJsAdapter', () => {
  beforeEach(() => {
    dashPlayer = new FakeDashPlayer();
  });

  it('initialises dash.js and exposes levels', async () => {
    const video = makeVideo();
    const adapter = new DashJsAdapter(video);
    await adapter.load('/media/manifest.mpd');
    expect(dashPlayer.initialize).toHaveBeenCalledWith(video, '/media/manifest.mpd', true);
    expect(adapter.levels().map((l) => l.label)).toEqual(['360p', '1080p']);
  });

  it('manual selection disables ABR and Auto re-enables it', () => {
    const adapter = new DashJsAdapter(makeVideo());
    adapter.setLevel(0);
    expect(adapter.isAuto()).toBe(false);
    expect(dashPlayer.setQualityFor).toHaveBeenCalledWith('video', 0, true);
    expect(dashPlayer.settings.at(-1)).toEqual({
      streaming: { abr: { autoSwitchBitrate: { video: false } } },
    });
    adapter.setAuto();
    expect(adapter.isAuto()).toBe(true);
    expect(dashPlayer.settings.at(-1)).toEqual({
      streaming: { abr: { autoSwitchBitrate: { video: true } } },
    });
  });

  it('tracks rendered quality changes for video only', () => {
    const adapter = new DashJsAdapter(makeVideo());
    dashPlayer.fire('qualityChangeRequested', { mediaType: 'video', newQuality: 0 });
    expect(adapter.stats().downloadLevel).toBe(0);
    dashPlayer.fire('qualityChangeRendered', { mediaType: 'video', newQuality: 1 });
    dashPlayer.fire('qualityChangeRendered', { mediaType: 'audio', newQuality: 0 });
    dashPlayer.fire('qualityChangeRendered', { mediaType: 'video', newQuality: 0 });
    const stats = adapter.stats();
    expect(stats.currentLevel).toBe(0);
    expect(stats.switches).toBe(1);
    expect(stats.bandwidthEstimate).toBe(3_500_000);
    expect(stats.resolution).toBe('640x360');
  });

  it('treats download errors as recoverable and others as fatal', () => {
    const adapter = new DashJsAdapter(makeVideo());
    const onError = vi.fn();
    adapter.on('error', onError);
    dashPlayer.fire('error', { error: { code: 27, message: 'segment 404' } });
    expect(onError).toHaveBeenLastCalledWith('network', expect.any(String), true);
    dashPlayer.fire('error', { error: { code: 10, message: 'manifest parse' } });
    expect(onError).toHaveBeenLastCalledWith('fatal', 'Playback failed: manifest parse', false);
  });

  it('resets the player on destroy', () => {
    const adapter = new DashJsAdapter(makeVideo());
    adapter.destroy();
    expect(dashPlayer.reset).toHaveBeenCalled();
  });
});
