import { Link } from 'react-router-dom';

import { formatDuration, formatRelative } from '../lib/format';
import type { Video } from '../lib/types';
import { ProgressBar, StatusBadge } from './ui';

export function VideoCard({ video }: { video: Video }) {
  const job = video.latest_job;
  const processing = video.status === 'PROCESSING' && job;
  const target = video.status === 'READY' ? `/watch/${video.id}` : `/upload?job=${job?.id ?? ''}`;
  return (
    <Link
      to={target}
      className="group overflow-hidden rounded-xl border border-ink-800 bg-ink-900 transition hover:-translate-y-0.5 hover:border-ink-600"
      data-testid="video-card"
    >
      <div className="relative aspect-video bg-ink-850">
        {video.thumbnail_url ? (
          <img
            src={video.thumbnail_url}
            alt=""
            loading="lazy"
            className="h-full w-full object-cover transition group-hover:scale-[1.02]"
          />
        ) : (
          <div className="flex h-full items-center justify-center text-xs text-ink-400">
            {processing ? 'Processing…' : 'No preview'}
          </div>
        )}
        {video.duration_seconds != null && (
          <span className="absolute bottom-2 right-2 rounded bg-black/75 px-1.5 py-0.5 font-mono text-[11px]">
            {formatDuration(video.duration_seconds)}
          </span>
        )}
      </div>
      <div className="space-y-2 p-3.5">
        <div className="flex items-start justify-between gap-3">
          <h3 className="line-clamp-1 text-sm font-medium" title={video.title}>
            {video.title}
          </h3>
          <StatusBadge status={video.status} />
        </div>
        {processing && job ? (
          <div className="space-y-1">
            <ProgressBar value={job.progress} />
            <p className="text-[11px] text-ink-400">
              {job.status.toLowerCase()} · {Math.round(job.progress)}%
            </p>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-1.5">
            {video.renditions.map((r) => (
              <span
                key={r.name}
                className="rounded bg-ink-800 px-1.5 py-0.5 font-mono text-[10px] text-ink-300"
              >
                {r.name}
              </span>
            ))}
            <span className="ml-auto text-[11px] text-ink-400">
              {formatRelative(video.created_at)}
            </span>
          </div>
        )}
      </div>
    </Link>
  );
}
