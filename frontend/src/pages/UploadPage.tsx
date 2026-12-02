import { useCallback, useEffect, useRef, useState, type DragEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { Button, Card, ErrorState, ProgressBar, StatusBadge } from '../components/ui';
import { cx } from '../lib/cx';
import { useJob } from '../hooks/useJob';
import { api, errorMessage } from '../lib/api';
import { formatBytes } from '../lib/format';
import type { JobStatus } from '../lib/types';
import { uploadVideo, validateFile } from '../lib/upload';

const STAGES: JobStatus[] = ['QUEUED', 'PROBING', 'TRANSCODING', 'PACKAGING', 'UPLOADING', 'READY'];

type Phase = 'idle' | 'uploading' | 'submitting' | 'processing' | 'error';

export function UploadPage() {
  const [params, setParams] = useSearchParams();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [phase, setPhase] = useState<Phase>(params.get('job') ? 'processing' : 'idle');
  const [uploadPct, setUploadPct] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [videoId, setVideoId] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const jobId = params.get('job') || null;
  const { job, setJob } = useJob(jobId);

  useEffect(() => () => abortRef.current?.abort(), []);

  const pick = useCallback((f: File | undefined) => {
    if (!f) return;
    const problem = validateFile(f);
    setError(problem);
    setFile(problem ? null : f);
    if (!problem) setTitle(f.name.replace(/\.[^.]+$/, ''));
  }, []);

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    pick(e.dataTransfer.files[0]);
  };

  const start = async () => {
    if (!file) return;
    setError(null);
    setPhase('uploading');
    setUploadPct(0);
    abortRef.current = new AbortController();
    try {
      const video = await uploadVideo(file, title, setUploadPct, abortRef.current.signal);
      setVideoId(video.id);
      setPhase('submitting');
      const created = await api.createJob(video.id);
      setJob(created);
      setParams({ job: created.id }, { replace: true });
      setPhase('processing');
    } catch (e) {
      setError(errorMessage(e));
      setPhase('error');
    }
  };

  const retry = async () => {
    if (!job) return;
    setError(null);
    try {
      setJob(await api.retryJob(job.id));
      // Re-subscribe to the event stream for the requeued job.
      setParams({ job: job.id, r: String(Date.now()) }, { replace: true });
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const reset = () => {
    setFile(null);
    setTitle('');
    setPhase('idle');
    setError(null);
    setUploadPct(0);
    setVideoId(null);
    setParams({});
  };

  const busy = phase === 'uploading' || phase === 'submitting';
  const readyVideoId = job?.status === 'READY' ? job.video_id : null;

  return (
    <section className="mx-auto max-w-2xl">
      <h1 className="text-2xl font-semibold tracking-tight">Upload</h1>
      <p className="mt-1 text-sm text-ink-400">
        MP4, MOV, MKV, WebM or AVI up to 2 GB. Files over 64 MB upload straight to storage in
        parallel parts.
      </p>

      {phase !== 'processing' && (
        <Card className="mt-6 p-5">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            onClick={() => !busy && inputRef.current?.click()}
            onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && inputRef.current?.click()}
            role="button"
            tabIndex={0}
            aria-label="Choose a video file"
            data-testid="dropzone"
            className={cx(
              'flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-12 text-center transition',
              dragging
                ? 'border-brand-500 bg-brand-500/5'
                : 'border-ink-700 hover:border-ink-600 hover:bg-ink-850',
            )}
          >
            <svg
              viewBox="0 0 24 24"
              className="mb-3 h-9 w-9 text-ink-400"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
            >
              <path
                d="M12 16V4m0 0-4 4m4-4 4 4M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            {file ? (
              <>
                <p className="font-medium">{file.name}</p>
                <p className="text-xs text-ink-400">{formatBytes(file.size)}</p>
              </>
            ) : (
              <>
                <p className="font-medium">Drop a video here</p>
                <p className="text-xs text-ink-400">or click to browse</p>
              </>
            )}
            <input
              ref={inputRef}
              type="file"
              accept="video/*"
              className="hidden"
              data-testid="file-input"
              onChange={(e) => pick(e.target.files?.[0])}
            />
          </div>

          {file && (
            <label className="mt-4 block text-sm">
              <span className="text-ink-300">Title</span>
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                maxLength={255}
                disabled={busy}
                className="mt-1 w-full rounded-lg border border-ink-700 bg-ink-850 px-3 py-2 text-sm outline-none focus:border-brand-500"
              />
            </label>
          )}

          {phase === 'uploading' && (
            <div className="mt-4 space-y-1.5">
              <ProgressBar value={uploadPct * 100} label="Upload progress" />
              <p className="text-xs text-ink-400">Uploading… {Math.round(uploadPct * 100)}%</p>
            </div>
          )}
          {phase === 'submitting' && <p className="mt-4 text-xs text-ink-400">Submitting job…</p>}
          {error && (
            <div className="mt-4">
              <ErrorState message={error} onRetry={file && videoId === null ? start : undefined} />
            </div>
          )}

          <div className="mt-5 flex justify-end gap-2">
            {phase === 'uploading' && (
              <Button variant="ghost" onClick={() => abortRef.current?.abort()}>
                Cancel
              </Button>
            )}
            <Button variant="primary" onClick={start} disabled={!file || busy}>
              {busy ? 'Working…' : 'Upload & transcode'}
            </Button>
          </div>
        </Card>
      )}

      {phase === 'processing' && (
        <Card className="mt-6 p-5" data-testid="job-progress">
          {!job ? (
            <p className="text-sm text-ink-400">Connecting to job…</p>
          ) : (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-sm font-medium">Encoding job</p>
                  <p className="font-mono text-[11px] text-ink-400">{job.id}</p>
                </div>
                <StatusBadge status={job.status} />
              </div>
              <ProgressBar value={job.progress} label="Encoding progress" />
              <ol className="grid grid-cols-6 gap-1 text-center text-[10px] uppercase tracking-wide">
                {STAGES.map((s, i) => {
                  const current = STAGES.indexOf(job.status);
                  const done = current > i || job.status === 'READY';
                  const active = current === i && job.status !== 'READY';
                  return (
                    <li
                      key={s}
                      className={cx(
                        'rounded py-1',
                        done && 'bg-brand-500/15 text-brand-400',
                        active && 'bg-violet-500/15 text-violet-300',
                        !done && !active && 'bg-ink-850 text-ink-400',
                      )}
                    >
                      {s.toLowerCase()}
                    </li>
                  );
                })}
              </ol>
              <p className="text-sm text-ink-300">
                {Math.round(job.progress)}% · {job.current_stage ?? job.status.toLowerCase()}
              </p>

              {job.status === 'FAILED' && (
                <div className="space-y-3">
                  <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-lg bg-red-500/10 p-3 text-xs text-red-200">
                    {job.error_message}
                  </pre>
                  <Button variant="danger" onClick={retry}>
                    Retry job
                  </Button>
                </div>
              )}
              {job.status === 'CANCELLED' && <Button onClick={retry}>Restart job</Button>}
              {readyVideoId && (
                <div className="flex flex-wrap items-center gap-3 rounded-lg bg-emerald-500/10 p-3 text-sm text-emerald-200">
                  Ready to stream
                  {job.metrics?.encode_seconds != null && (
                    <span className="text-emerald-300/80">
                      · encoded in {job.metrics.encode_seconds}s (
                      {job.metrics.encode_speed_x_realtime}× realtime)
                    </span>
                  )}
                  <Link to={`/watch/${readyVideoId}`} className="ml-auto">
                    <Button variant="primary">Watch now</Button>
                  </Link>
                </div>
              )}
              {error && <ErrorState message={error} />}
              <div className="flex justify-end">
                <Button variant="ghost" onClick={reset}>
                  Upload another
                </Button>
              </div>
            </div>
          )}
        </Card>
      )}
    </section>
  );
}
