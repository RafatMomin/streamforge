import type { PlayerEvents } from './types';

type Listeners = { [K in keyof PlayerEvents]: Set<PlayerEvents[K]> };

export class Emitter {
  private listeners: Listeners = {
    levels: new Set(),
    levelSwitched: new Set(),
    segment: new Set(),
    stall: new Set(),
    error: new Set(),
  };

  on<K extends keyof PlayerEvents>(event: K, cb: PlayerEvents[K]): () => void {
    this.listeners[event].add(cb);
    return () => this.listeners[event].delete(cb);
  }

  emit<K extends keyof PlayerEvents>(event: K, ...args: Parameters<PlayerEvents[K]>): void {
    this.listeners[event].forEach((cb) =>
      (cb as (...a: Parameters<PlayerEvents[K]>) => void)(...args),
    );
  }

  clear(): void {
    Object.values(this.listeners).forEach((s) => s.clear());
  }
}

/** Seconds buffered ahead of currentTime, from the media element itself. */
export function bufferAhead(video: HTMLVideoElement): number {
  const t = video.currentTime;
  for (let i = 0; i < video.buffered.length; i++) {
    if (video.buffered.start(i) <= t + 0.25 && video.buffered.end(i) >= t) {
      return Math.max(0, video.buffered.end(i) - t);
    }
  }
  return 0;
}

export function frameStats(video: HTMLVideoElement): { dropped: number; total: number } {
  const q = video.getVideoPlaybackQuality?.();
  return { dropped: q?.droppedVideoFrames ?? 0, total: q?.totalVideoFrames ?? 0 };
}
