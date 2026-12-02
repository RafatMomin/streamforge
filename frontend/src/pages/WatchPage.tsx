import { useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';

import { LiveCharts } from '../components/player/LiveCharts';
import { NetworkPanel } from '../components/player/NetworkPanel';
import { QualitySelector } from '../components/player/QualitySelector';
import { StatsPanel } from '../components/player/StatsPanel';
import { Button, Card, ErrorState, Spinner, StatusBadge } from '../components/ui';
import { cx } from '../lib/cx';
import { useResource } from '../hooks/useResource';
import { api } from '../lib/api';
import { formatBitrate, formatBytes, formatDuration } from '../lib/format';
import type { Video } from '../lib/types';
import type { Protocol } from '../player/types';
import { usePlayer } from '../player/usePlayer';

export function WatchPage() {
  const { id = '' } = useParams();
  const { data: video, error, loading, reload } = useResource(() => api.getVideo(id), [id]);

  if (loading && !video) return <Spinner label="Loading video" />;
  if (error || !video) return <ErrorState message={error ?? 'Video not found'} onRetry={reload} />;
  if (video.status !== 'READY' || !video.hls_url || !video.dash_url) {
    return (
      <Card className="p-6">
        <div className="flex items-center gap-3">
          <h1 className="text-lg font-semibold">{video.title}</h1>
          <StatusBadge status={video.status} />
        </div>
        <p className="mt-2 text-sm text-ink-400">This video is not ready to play yet.</p>
        {video.latest_job && (
          <Link to={`/upload?job=${video.latest_job.id}`} className="mt-4 inline-block">
            <Button>View job progress</Button>
          </Link>
        )}
      </Card>
    );
  }
  return <Watch video={video} />;
}

function Watch({ video }: { video: Video }) {
  const [params, setParams] = useSearchParams();
  const protocol: Protocol = params.get('protocol') === 'dash' ? 'dash' : 'hls';
  const [showStats, setShowStats] = useState(true);
  const videoRef = useRef<HTMLVideoElement>(null);
  const url = protocol === 'hls' ? video.hls_url : video.dash_url;
  const player = usePlayer(videoRef, url, protocol);

  const setProtocol = (p: Protocol) => setParams({ protocol: p }, { replace: true });

  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{video.title}</h1>
          <p className="mt-1 text-sm text-ink-400">
            {video.source_width}×{video.source_height} source ·{' '}
            {formatDuration(video.duration_seconds)} · {formatBytes(video.size_bytes)} ·{' '}
            {video.renditions.length} renditions
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex rounded-lg border border-ink-700 bg-ink-850 p-0.5" role="tablist">
            {(['hls', 'dash'] as const).map((p) => (
              <button
                key={p}
                type="button"
                role="tab"
                aria-selected={protocol === p}
                data-testid={`protocol-${p}`}
                onClick={() => setProtocol(p)}
                className={cx(
                  'rounded-md px-3 py-1.5 text-sm transition',
                  protocol === p ? 'bg-ink-700 text-ink-100' : 'text-ink-400 hover:text-ink-100',
                )}
              >
                {p === 'hls' ? 'HLS · hls.js' : 'DASH · dash.js'}
              </button>
            ))}
          </div>
          <Button variant="ghost" onClick={() => setShowStats((s) => !s)} aria-pressed={showStats}>
            {showStats ? 'Hide stats' : 'Stats for nerds'}
          </Button>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-[1fr_320px]">
        <div className="space-y-3">
          <div className="relative overflow-hidden rounded-xl border border-ink-800 bg-black">
            <video
              ref={videoRef}
              controls
              muted
              playsInline
              poster={video.poster_url ?? undefined}
              className="aspect-video w-full"
              data-testid="video"
            />
            {player.notice && (
              <div className="absolute left-3 top-3 rounded-md bg-amber-500/90 px-2 py-1 text-xs text-black">
                {player.notice}
              </div>
            )}
          </div>
          {player.error && <ErrorState message={player.error} />}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <QualitySelector
              levels={player.levels}
              auto={player.auto}
              playingLevel={player.stats?.currentLevel ?? -1}
              selectedLevel={player.selectedLevel}
              onSelectLevel={player.setLevel}
              onAuto={player.setAuto}
            />
            <span className="font-mono text-xs text-ink-400" data-testid="now-playing">
              {player.stats?.resolution ?? '—'} · {formatBitrate(player.stats?.currentBitrate)}
            </span>
          </div>
        </div>
        <div className="space-y-4">
          {showStats && (
            <StatsPanel
              stats={player.stats}
              downloadingLabel={
                player.levels.find((l) => l.index === player.stats?.downloadLevel)?.label
              }
            />
          )}
          <NetworkPanel />
        </div>
      </div>

      <LiveCharts
        timeline={player.timeline}
        switches={player.switches}
        maxLadderKbps={Math.max(0, ...player.levels.map((l) => l.bitrate / 1000))}
      />

      <Card className="overflow-x-auto p-4">
        <h3 className="mb-3 text-sm font-medium">Encoding ladder</h3>
        <table className="w-full text-left text-sm">
          <thead className="text-xs uppercase tracking-wide text-ink-400">
            <tr>
              <th className="py-1.5 pr-4">Rendition</th>
              <th className="pr-4">Resolution</th>
              <th className="pr-4">Video</th>
              <th className="pr-4">Audio</th>
              <th className="pr-4">Codec</th>
              <th>Segments</th>
            </tr>
          </thead>
          <tbody className="font-mono text-xs">
            {video.renditions.map((r) => (
              <tr key={r.name} className="border-t border-ink-800">
                <td className="py-1.5 pr-4 font-sans text-sm">{r.name}</td>
                <td className="pr-4">
                  {r.width}×{r.height}
                </td>
                <td className="pr-4">{formatBitrate(r.video_bitrate)}</td>
                <td className="pr-4">{formatBitrate(r.audio_bitrate)}</td>
                <td className="pr-4">{r.codec}</td>
                <td>{r.segment_count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </section>
  );
}
