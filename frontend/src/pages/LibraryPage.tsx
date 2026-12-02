import { Link } from 'react-router-dom';

import { Button, EmptyState, ErrorState, Spinner } from '../components/ui';
import { VideoCard } from '../components/VideoCard';
import { useResource } from '../hooks/useResource';
import { api } from '../lib/api';

export function LibraryPage() {
  const { data, error, loading, reload } = useResource(() => api.listVideos({ limit: 48 }), [], {
    // Refresh quickly while something is processing, otherwise slowly.
    refreshMs: (d) =>
      d?.items.some((v) => v.status === 'PROCESSING' || v.status === 'UPLOADING') ? 2000 : 15000,
  });

  return (
    <section>
      <div className="mb-6 flex items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Library</h1>
          <p className="mt-1 text-sm text-ink-400">
            {data ? `${data.total} video${data.total === 1 ? '' : 's'}` : 'Your videos'} · adaptive
            HLS + DASH
          </p>
        </div>
        <Link to="/upload">
          <Button variant="primary">Upload video</Button>
        </Link>
      </div>

      {loading && !data ? (
        <Spinner label="Loading library" />
      ) : error && !data ? (
        <ErrorState message={error} onRetry={reload} />
      ) : data && data.items.length === 0 ? (
        <EmptyState
          title="No videos yet"
          body="Upload a video and StreamForge will transcode it into a 360p–1080p ladder for HLS and DASH."
          action={
            <Link to="/upload">
              <Button variant="primary">Upload your first video</Button>
            </Link>
          }
        />
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {data?.items.map((v) => (
            <VideoCard key={v.id} video={v} />
          ))}
        </div>
      )}
    </section>
  );
}
