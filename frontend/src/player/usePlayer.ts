import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';

import { createAdapter } from './createAdapter';
import {
  sortLevels,
  type PlayerAdapter,
  type PlayerStats,
  type Protocol,
  type QualityLevel,
} from './types';

export interface TimelinePoint {
  /** Seconds since the player was created. */
  t: number;
  bitrateKbps: number;
  height: number;
  /** Height of the rendition ABR is downloading (leads `height` by the buffer length). */
  downloadHeight: number;
  bufferSec: number;
  bandwidthKbps: number;
}

export interface SwitchMarker {
  t: number;
  height: number;
  bitrateKbps: number;
}

export interface PlayerState {
  ready: boolean;
  levels: QualityLevel[];
  auto: boolean;
  /** Level the user locked to, or -1 for Auto. */
  selectedLevel: number;
  stats: PlayerStats | null;
  timeline: TimelinePoint[];
  switches: SwitchMarker[];
  error: string | null;
  notice: string | null;
}

const MAX_POINTS = 600;
const SAMPLE_MS = 500;

/** Exposed on window for the Playwright ABR tests (read-only snapshot of what the UI shows). */
declare global {
  interface Window {
    __streamforge?: { protocol: Protocol; state: () => PlayerState; startedAt: number };
  }
}

export type CreateAdapterFn = typeof createAdapter;

export function usePlayer(
  videoRef: RefObject<HTMLVideoElement | null>,
  url: string | null,
  protocol: Protocol,
  create: CreateAdapterFn = createAdapter,
) {
  const adapterRef = useRef<PlayerAdapter | null>(null);
  const [state, setState] = useState<PlayerState>(initialState);
  const stateRef = useRef(state);
  stateRef.current = state;

  useEffect(() => {
    const video = videoRef.current;
    if (!video || !url) return;
    let cancelled = false;
    let adapter: PlayerAdapter | null = null;
    const startedAt = performance.now();
    const now = () => (performance.now() - startedAt) / 1000;
    setState(initialState());

    const unsubs: (() => void)[] = [];
    let timer: number | undefined;

    create(protocol, video)
      .then(async (a) => {
        if (cancelled) {
          a.destroy();
          return;
        }
        adapter = a;
        adapterRef.current = a;
        unsubs.push(
          a.on('levels', (levels) =>
            setState((s) => ({ ...s, ready: true, levels: sortLevels(levels) })),
          ),
          a.on('levelSwitched', (index) => {
            const level = a.levels().find((l) => l.index === index);
            if (!level) return;
            setState((s) => ({
              ...s,
              switches: [
                ...s.switches,
                { t: now(), height: level.height, bitrateKbps: Math.round(level.bitrate / 1000) },
              ],
            }));
          }),
          a.on('error', (_kind, message, recovering) =>
            setState((s) =>
              recovering ? { ...s, notice: message } : { ...s, error: message, notice: null },
            ),
          ),
        );
        timer = window.setInterval(() => {
          const stats = a.stats();
          const downloading = a.levels().find((l) => l.index === stats.downloadLevel);
          setState((s) => ({
            ...s,
            auto: a.isAuto(),
            stats,
            notice: s.notice && stats.bufferLength > 1 ? null : s.notice,
            timeline: [
              ...s.timeline.slice(-(MAX_POINTS - 1)),
              {
                t: now(),
                bitrateKbps: Math.round(stats.currentBitrate / 1000),
                height: Number(stats.resolution?.split('x')[1] ?? 0),
                downloadHeight: downloading?.height ?? 0,
                bufferSec: Math.round(stats.bufferLength * 100) / 100,
                bandwidthKbps: Math.round(stats.bandwidthEstimate / 1000),
              },
            ],
          }));
        }, SAMPLE_MS);
        window.__streamforge = { protocol, state: () => stateRef.current, startedAt };
        await a.load(url);
      })
      .catch((err: unknown) => {
        if (!cancelled) setState((s) => ({ ...s, error: String((err as Error)?.message ?? err) }));
      });

    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearInterval(timer);
      unsubs.forEach((u) => u());
      adapter?.destroy();
      adapterRef.current = null;
      if (window.__streamforge?.startedAt === startedAt) delete window.__streamforge;
    };
  }, [videoRef, url, protocol, create]);

  const setLevel = useCallback((index: number) => {
    adapterRef.current?.setLevel(index);
    setState((s) => ({ ...s, auto: false, selectedLevel: index }));
  }, []);

  const setAuto = useCallback(() => {
    adapterRef.current?.setAuto();
    setState((s) => ({ ...s, auto: true, selectedLevel: -1 }));
  }, []);

  return { ...state, setLevel, setAuto };
}

function initialState(): PlayerState {
  return {
    ready: false,
    levels: [],
    auto: true,
    selectedLevel: -1,
    stats: null,
    timeline: [],
    switches: [],
    error: null,
    notice: null,
  };
}
