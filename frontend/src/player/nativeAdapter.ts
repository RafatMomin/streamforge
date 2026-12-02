import { Emitter, bufferAhead, frameStats } from './emitter';
import type { PlayerAdapter, PlayerStats, QualityLevel } from './types';

/**
 * Safari / iOS fallback when Media Source Extensions are unavailable. The browser does ABR
 * itself and exposes no level API, so the quality menu only offers "Auto".
 */
export class NativeHlsAdapter implements PlayerAdapter {
  readonly engine = 'native' as const;
  readonly protocol = 'hls' as const;
  private emitter = new Emitter();
  private stalls = 0;

  constructor(private readonly video: HTMLVideoElement) {
    video.addEventListener('waiting', this.onWaiting);
    video.addEventListener('error', this.onError);
  }

  private onWaiting = () => {
    if (this.video.currentTime > 0.1) {
      this.stalls++;
      this.emitter.emit('stall');
    }
  };

  private onError = () => {
    this.emitter.emit(
      'error',
      'fatal',
      this.video.error?.message || 'Native playback failed',
      false,
    );
  };

  async load(url: string): Promise<void> {
    this.video.src = url;
    this.emitter.emit('levels', []);
  }

  levels(): QualityLevel[] {
    return [];
  }
  setLevel(): void {}
  setAuto(): void {}
  isAuto(): boolean {
    return true;
  }

  stats(): PlayerStats {
    const frames = frameStats(this.video);
    const h = this.video.videoHeight;
    return {
      engine: this.engine,
      protocol: this.protocol,
      auto: true,
      currentLevel: -1,
      downloadLevel: -1,
      currentBitrate: 0,
      bandwidthEstimate: 0,
      bufferLength: bufferAhead(this.video),
      droppedFrames: frames.dropped,
      totalFrames: frames.total,
      switches: 0,
      stalls: this.stalls,
      lastSegment: null,
      resolution: h ? `${this.video.videoWidth}x${h}` : null,
    };
  }

  on: PlayerAdapter['on'] = (event, cb) => this.emitter.on(event, cb);

  destroy(): void {
    this.video.removeEventListener('waiting', this.onWaiting);
    this.video.removeEventListener('error', this.onError);
    this.emitter.clear();
    this.video.removeAttribute('src');
    this.video.load();
  }
}
