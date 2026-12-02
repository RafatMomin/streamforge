import Hls, { type ErrorData, type FragChangedData, type LevelSwitchingData } from 'hls.js';

import { Emitter, bufferAhead, frameStats } from './emitter';
import { levelLabel, type PlayerAdapter, type PlayerStats, type QualityLevel } from './types';

const MAX_MEDIA_RECOVERIES = 3;

export class HlsJsAdapter implements PlayerAdapter {
  readonly engine = 'hls.js' as const;
  readonly protocol = 'hls' as const;
  private hls: Hls;
  private emitter = new Emitter();
  private switches = 0;
  private stalls = 0;
  private lastSegment: string | null = null;
  private mediaRecoveries = 0;
  private playingLevel = -1;
  private loadingLevel = -1;

  constructor(
    private readonly video: HTMLVideoElement,
    HlsCtor: typeof Hls = Hls,
  ) {
    this.hls = new HlsCtor({
      // Start from the bandwidth estimate rather than always the first level.
      startLevel: -1,
      capLevelToPlayerSize: false,
      // hls.js buffers by *bytes* (60 MB) by default, which on a fast link means ~90 s of
      // 1080p. Cap the forward buffer at 30 s so it matches dash.js and ABR reacts comparably.
      maxBufferLength: 30,
      maxMaxBufferLength: 30,
      backBufferLength: 30,
    });
    const E = HlsCtor.Events;
    this.hls.on(E.MANIFEST_PARSED, () => this.emitter.emit('levels', this.levels()));
    // LEVEL_SWITCHING = ABR decided to *download* a new level. (LEVEL_SWITCHED, despite its
    // name, fires later, once that level is actually playing.)
    this.hls.on(E.LEVEL_SWITCHING, (_e, data: LevelSwitchingData) => {
      this.loadingLevel = data.level;
    });
    // FRAG_CHANGED = the fragment at the playhead changed, i.e. what is actually rendering.
    this.hls.on(E.FRAG_CHANGED, (_e, data: FragChangedData) => {
      if (data.frag.type !== 'main' || data.frag.level === this.playingLevel) return;
      if (this.playingLevel !== -1) this.switches++;
      this.playingLevel = data.frag.level;
      this.emitter.emit('levelSwitched', data.frag.level);
    });
    this.hls.on(E.FRAG_LOADED, (_e, data) => {
      if (data.frag.type === 'main') {
        this.lastSegment = data.frag.url;
        this.emitter.emit('segment', data.frag.url);
      }
    });
    this.hls.on(E.ERROR, (_e, data: ErrorData) => this.onError(data, HlsCtor));
    video.addEventListener('waiting', this.onWaiting);
  }

  private onWaiting = () => {
    if (this.video.currentTime > 0.1 && !this.video.seeking) {
      this.stalls++;
      this.emitter.emit('stall');
    }
  };

  private onError(data: ErrorData, HlsCtor: typeof Hls) {
    if (!data.fatal) return;
    const T = HlsCtor.ErrorTypes;
    if (data.type === T.NETWORK_ERROR) {
      this.emitter.emit('error', 'network', `Network error (${data.details}); retrying…`, true);
      this.hls.startLoad();
    } else if (data.type === T.MEDIA_ERROR && this.mediaRecoveries < MAX_MEDIA_RECOVERIES) {
      this.mediaRecoveries++;
      this.emitter.emit('error', 'media', `Media error (${data.details}); recovering…`, true);
      this.hls.recoverMediaError();
    } else {
      this.emitter.emit('error', 'fatal', `Playback failed: ${data.details}`, false);
      this.hls.destroy();
    }
  }

  async load(url: string): Promise<void> {
    this.hls.attachMedia(this.video);
    this.hls.loadSource(url);
  }

  levels(): QualityLevel[] {
    return this.hls.levels.map((l, index) => ({
      index,
      width: l.width,
      height: l.height,
      // AVERAGE-BANDWIDTH when present (closer to the nominal ladder rate than peak BANDWIDTH).
      bitrate: l.averageBitrate || l.bitrate,
      label: levelLabel(l.height),
    }));
  }

  setLevel(index: number): void {
    // currentLevel flushes the buffer and switches immediately (what a user expects from a click).
    this.hls.currentLevel = index;
  }

  setAuto(): void {
    this.hls.currentLevel = -1;
    this.hls.nextLevel = -1;
  }

  isAuto(): boolean {
    return this.hls.autoLevelEnabled;
  }

  stats(): PlayerStats {
    const level = this.hls.levels[this.playingLevel];
    const frames = frameStats(this.video);
    const levelBitrate = level ? level.averageBitrate || level.bitrate : 0;
    return {
      engine: this.engine,
      protocol: this.protocol,
      auto: this.isAuto(),
      currentLevel: this.playingLevel,
      downloadLevel: this.loadingLevel,
      currentBitrate: levelBitrate,
      bandwidthEstimate: Number.isFinite(this.hls.bandwidthEstimate)
        ? this.hls.bandwidthEstimate
        : 0,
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
    this.hls.destroy();
  }
}
