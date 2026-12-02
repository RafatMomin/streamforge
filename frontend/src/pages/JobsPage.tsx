import { useState } from 'react';
import { Link } from 'react-router-dom';

import {
  Button,
  EmptyState,
  ErrorState,
  ProgressBar,
  Spinner,
  StatusBadge,
} from '../components/ui';
import { useResource } from '../hooks/useResource';
import { api, errorMessage } from '../lib/api';
import { formatDuration, formatRelative, jobElapsed } from '../lib/format';
import { ACTIVE_JOB_STATES, type Job, type JobStatus } from '../lib/types';

const FILTERS: (JobStatus | 'ALL')[] = [
  'ALL',
  'QUEUED',
  'TRANSCODING',
  'READY',
  'FAILED',
  'CANCELLED',
];

export function JobsPage() {
  const [filter, setFilter] = useState<JobStatus | 'ALL'>('ALL');
  const [actionError, setActionError] = useState<string | null>(null);
  const { data, error, loading, reload } = useResource(
    () => api.listJobs({ limit: 50, status: filter === 'ALL' ? undefined : filter }),
    [filter],
    {
      refreshMs: (d) => (d?.items.some((j) => ACTIVE_JOB_STATES.includes(j.status)) ? 1500 : 8000),
    },
  );

  const act = async (fn: () => Promise<Job>) => {
    setActionError(null);
    try {
      await fn();
      await reload();
    } catch (e) {
      setActionError(errorMessage(e));
    }
  };

  return (
    <section>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Encoding jobs</h1>
          <p className="mt-1 text-sm text-ink-400">Live view of the Celery transcoding queue</p>
        </div>
        <div className="flex flex-wrap gap-1">
          {FILTERS.map((f) => (
            <button
              key={f}
              type="button"
              onClick={() => setFilter(f)}
              className={`rounded-lg px-2.5 py-1 text-xs ${filter === f ? 'bg-ink-700 text-ink-100' : 'text-ink-400 hover:text-ink-100'}`}
            >
              {f.toLowerCase()}
            </button>
          ))}
        </div>
      </div>
      {actionError && (
        <div className="mb-4">
          <ErrorState message={actionError} />
        </div>
      )}
      {loading && !data ? (
        <Spinner label="Loading jobs" />
      ) : error && !data ? (
        <ErrorState message={error} onRetry={reload} />
      ) : !data?.items.length ? (
        <EmptyState
          title="No jobs"
          body="Jobs appear here when videos are submitted for encoding."
        />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-ink-800">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead className="bg-ink-900 text-xs uppercase tracking-wide text-ink-400">
              <tr>
                <th className="px-4 py-2.5">Job</th>
                <th className="px-4">Status</th>
                <th className="w-48 px-4">Progress</th>
                <th className="px-4">Duration</th>
                <th className="px-4">Created</th>
                <th className="px-4">Error</th>
                <th className="px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((j) => {
                const active = ACTIVE_JOB_STATES.includes(j.status);
                const elapsed = jobElapsed(j.started_at, j.finished_at);
                return (
                  <tr
                    key={j.id}
                    className="border-t border-ink-800 align-middle"
                    data-testid="job-row"
                  >
                    <td className="px-4 py-3">
                      <Link
                        to={j.status === 'READY' ? `/watch/${j.video_id}` : `/upload?job=${j.id}`}
                        className="font-mono text-xs text-ink-300 hover:text-brand-400"
                      >
                        {j.id.slice(0, 8)}
                      </Link>
                      {j.retry_count > 0 && (
                        <span className="ml-2 text-[10px] text-ink-400">retry {j.retry_count}</span>
                      )}
                    </td>
                    <td className="px-4">
                      <StatusBadge status={j.status} />
                    </td>
                    <td className="px-4">
                      <div className="flex items-center gap-2">
                        <ProgressBar value={j.progress} />
                        <span className="w-10 text-right font-mono text-xs text-ink-400">
                          {Math.round(j.progress)}%
                        </span>
                      </div>
                    </td>
                    <td className="px-4 font-mono text-xs text-ink-300">
                      {formatDuration(elapsed)}
                    </td>
                    <td className="px-4 text-xs text-ink-400">{formatRelative(j.created_at)}</td>
                    <td
                      className="max-w-[220px] truncate px-4 text-xs text-red-300"
                      title={j.error_message ?? ''}
                    >
                      {j.error_message?.split('\n')[0] ?? ''}
                    </td>
                    <td className="px-4 text-right">
                      {active && (
                        <Button variant="ghost" onClick={() => act(() => api.cancelJob(j.id))}>
                          Cancel
                        </Button>
                      )}
                      {(j.status === 'FAILED' || j.status === 'CANCELLED') && (
                        <Button onClick={() => act(() => api.retryJob(j.id))}>Retry</Button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
