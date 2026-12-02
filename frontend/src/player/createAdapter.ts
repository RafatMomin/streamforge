import type { PlayerAdapter, Protocol } from './types';

function supportsMse(): boolean {
  const w = window as unknown as { ManagedMediaSource?: unknown; MediaSource?: unknown };
  return Boolean(w.ManagedMediaSource ?? w.MediaSource);
}

/** Lazily loads only the engine needed (HLS.js and dash.js are split into separate chunks). */
export async function createAdapter(
  protocol: Protocol,
  video: HTMLVideoElement,
): Promise<PlayerAdapter> {
  if (protocol === 'dash') {
    const { DashJsAdapter } = await import('./dashAdapter');
    return new DashJsAdapter(video);
  }
  const { default: Hls } = await import('hls.js');
  if (Hls.isSupported()) {
    const { HlsJsAdapter } = await import('./hlsAdapter');
    return new HlsJsAdapter(video);
  }
  if (!supportsMse() && video.canPlayType('application/vnd.apple.mpegurl')) {
    const { NativeHlsAdapter } = await import('./nativeAdapter');
    return new NativeHlsAdapter(video);
  }
  throw new Error('This browser cannot play HLS');
}
