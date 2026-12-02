import { formatBitrate } from '../../lib/format';
import type { PlayerStats } from '../../player/types';

export function StatsPanel({
  stats,
  downloadingLabel,
}: {
  stats: PlayerStats | null;
  downloadingLabel?: string;
}) {
  const rows: [string, string][] = stats
    ? [
        ['Protocol', `${stats.protocol.toUpperCase()} (${stats.engine})`],
        ['Mode', stats.auto ? 'ABR (auto)' : 'Manual lock'],
        ['Rendering', stats.resolution ?? '—'],
        ['Downloading', downloadingLabel ?? '—'],
        ['Rendition bitrate', formatBitrate(stats.currentBitrate)],
        ['Est. bandwidth', formatBitrate(stats.bandwidthEstimate)],
        ['Buffer ahead', `${stats.bufferLength.toFixed(1)} s`],
        ['Dropped frames', `${stats.droppedFrames} / ${stats.totalFrames}`],
        ['Quality switches', String(stats.switches)],
        ['Stalls', String(stats.stalls)],
        ['Last segment', stats.lastSegment ? shortName(stats.lastSegment) : '—'],
      ]
    : [];
  return (
    <div
      className="rounded-xl border border-ink-800 bg-black/60 p-4 font-mono text-xs"
      data-testid="stats-panel"
    >
      <p className="mb-2 text-[10px] uppercase tracking-widest text-ink-400">Stats for nerds</p>
      {stats ? (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
          {rows.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-ink-400">{k}</dt>
              <dd className="truncate text-ink-100" title={v}>
                {v}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="text-ink-400">Waiting for playback…</p>
      )}
    </div>
  );
}

function shortName(url: string): string {
  try {
    return new URL(url, window.location.href).pathname.split('/').pop() ?? url;
  } catch {
    return url;
  }
}
