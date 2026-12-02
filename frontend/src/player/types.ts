export type Protocol = 'hls' | 'dash';
export type Engine = 'hls.js' | 'dash.js' | 'native';

export interface QualityLevel {
  /** Index used with setLevel(). */
  index: number;
  width: number;
  height: number;
  /** Video bitrate in bits/s as advertised by the manifest. */
  bitrate: number;
  label: string;
}

export interface PlayerStats {
  engine: Engine;
  protocol: Protocol;
  auto: boolean;
  /** Index of the level currently *rendering* (what the viewer sees). -1 if unknown. */
  currentLevel: number;
  /** Index of the level ABR is currently *downloading* (the latest decision). -1 if unknown. */
  downloadLevel: number;
  currentBitrate: number;
  /** Estimated network throughput in bits/s. */
  bandwidthEstimate: number;
  /** Seconds of media buffered ahead of the playhead. */
  bufferLength: number;
  droppedFrames: number;
  totalFrames: number;
  switches: number;
  stalls: number;
  lastSegment: string | null;
  resolution: string | null;
}

export type PlayerErrorKind = 'network' | 'media' | 'fatal';

export interface PlayerEvents {
  levels: (levels: QualityLevel[]) => void;
  levelSwitched: (level: number) => void;
  segment: (url: string) => void;
  stall: () => void;
  error: (kind: PlayerErrorKind, message: string, recovering: boolean) => void;
}

/** The single interface the UI talks to; HLS.js and dash.js both hide behind it. */
export interface PlayerAdapter {
  readonly engine: Engine;
  readonly protocol: Protocol;
  load(url: string): Promise<void>;
  levels(): QualityLevel[];
  /** Lock to a level (disables ABR). */
  setLevel(index: number): void;
  /** Re-enable ABR. */
  setAuto(): void;
  isAuto(): boolean;
  stats(): PlayerStats;
  on<K extends keyof PlayerEvents>(event: K, cb: PlayerEvents[K]): () => void;
  destroy(): void;
}

export function levelLabel(height: number): string {
  return `${height}p`;
}

export function sortLevels(levels: QualityLevel[]): QualityLevel[] {
  return [...levels].sort((a, b) => a.height - b.height || a.bitrate - b.bitrate);
}

/** Label for the Auto option, e.g. "Auto (720p)" while ABR is rendering 720p. */
export function autoLabel(levels: QualityLevel[], playingLevel: number): string {
  const playing = levels.find((l) => l.index === playingLevel);
  return playing ? `Auto (${playing.label})` : 'Auto';
}
