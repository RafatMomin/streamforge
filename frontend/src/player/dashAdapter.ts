import * as dashjs from 'dashjs';

import { Emitter, bufferAhead, frameStats } from './emitter';
import { levelLabel, type PlayerAdapter, type PlayerStats, type QualityLevel } from './types';

type DashFactory = () => { create(): dashjs.MediaPlayerClass };

export class DashJsAdapter implements PlayerAdapter {
  readonly engine = 'dash.js' as const;
  readonly protocol = 'dash' as const;
  private player: dashjs.MediaPlayerClass;
  private emitter = new Emitter();
  private auto = true;
  private switches = 0;
  private stalls = 0;
  private playingLevel = -1;
  private loadingLevel = -1;
  private lastSegment: string | null = null;
  private networkRetries = 0;

  constructor(
    private readonly video: HTMLVideoElement,
    factory: DashFactory = dashjs.MediaPlayer as unknown as DashFactory,
  ) {
    this.player = factory().create();
    this.player.updateSettings({
      debug: { logLevel: 1 },
      streaming: {
        buffer: { fastSwitchEnabled: true, stableBufferTime: 20, bufferTimeAtTopQuality: 30 },
        abr: { autoSwitchBitrate: { video: true, audio: true } },
      },
    });
    const E = dashjs.MediaPlayer.events;
    this.player.on(E.STREAM_INITIALIZED, () => this.emitter.emit('levels', this.levels()));
    this.player.on(E.QUALITY_CHANGE_REQUESTED, (e: dashjs.QualityChangeRequestedEvent) => {
      if (e.mediaType === 'video') this.loadingLevel = e.newQuality;
    });
    this.player.on(E.QUALITY_CHANGE_RENDERED, (e: dashjs.QualityChangeRenderedEvent) => {
      if (e.mediaType !== 'video') return;
      if (this.playingLevel !== -1 && e.newQuality !== this.playingLevel) this.switches++;
      this.playingLevel = e.newQuality;
      this.emitter.emit('levelSwitched', e.newQuality);
    });
    this.player.on(E.FRAGMENT_LOADING_COMPLETED, (e: dashjs.FragmentLoadingCompletedEvent) => {
      const req = e.request as { mediaType?: string; url?: string; type?: string };
      if (req.mediaType === 'video' && req.type === 'MediaSegment' && req.url) {
        this.lastSegment = req.url;
        this.emitter.emit('segment', req.url);
      }
    });
    this.player.on(E.ERROR, (e: dashjs.ErrorEvent) => this.onError(e));
    video.addEventListener('waiting', this.onWaiting);
  }

  private onWaiting = () => {
    if (this.video.currentTime > 0.1 && !this.video.seeking) {
      this.stalls++;
      this.emitter.emit('stall');
    }
  };

  private onError(e: dashjs.ErrorEvent) {
    const err = (e as unknown as { error?: { code?: number; message?: string } }).error;
    const code = err?.code ?? 0;
    // dash.js codes 25-29 are download errors (manifest/segment); it retries internally.
    const isNetwork = code >= 25 && code <= 29;
    if (isNetwork && this.networkRetries < 5) {
      this.networkRetries++;
      this.emitter.emit('error', 'network', `Network error (${code}); retrying…`, true);
      return;
    }
    this.emitter.emit(
      'error',
      'fatal',
      `Playback failed: ${err?.message ?? 'unknown error'}`,
      false,
    );
  }

  async load(url: string): Promise<void> {
    this.player.initialize(this.video, url, true);
  }

  levels(): QualityLevel[] {
    try {
      return this.player.getBitrateInfoListFor('video').map((b) => ({
        index: b.qualityIndex,
        width: b.width,
        height: b.height,
        bitrate: b.bitrate,
        label: levelLabel(b.height),
      }));
    } catch {
      return []; // not initialised yet
    }
  }

  setLevel(index: number): void {
    this.auto = false;
    this.player.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: false } } } });
    this.player.setQualityFor('video', index, true);
  }

  setAuto(): void {
    this.auto = true;
    this.player.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: true } } } });
  }

  isAuto(): boolean {
    return this.auto;
  }

  stats(): PlayerStats {
    const level = this.levels().find((l) => l.index === this.playingLevel);
    const frames = frameStats(this.video);
    let throughputKbps = 0;
    try {
      throughputKbps = this.player.getAverageThroughput('video');
    } catch {
      /* not ready */
    }
    return {
      engine: this.engine,
      protocol: this.protocol,
      auto: this.auto,
      currentLevel: this.playingLevel,
      downloadLevel: this.loadingLevel,
      currentBitrate: level?.bitrate ?? 0,
      bandwidthEstimate: Number.isFinite(throughputKbps) ? throughputKbps * 1000 : 0,
      bufferLength: bufferAhead(this.video),
      droppedFrames: frames.dropped,
      totalFrames: frames.total,
      switches: this.switches,
      stalls: this.stalls,
      lastSegment: this.lastSegment,
      resolution: level ? `${level.width}x${level.height}` : null,
    };
  }

  on: PlayerAdapter['on'] = (event, cb) => this.emitter.on(event, cb);

  destroy(): void {
    this.video.removeEventListener('waiting', this.onWaiting);
    this.emitter.clear();
    try {
      this.player.reset();
    } catch {
      /* already torn down */
    }
  }
}
