import { useEffect, useState } from 'react';

import { api } from '../lib/api';
import { TERMINAL_JOB_STATES, type Job } from '../lib/types';

/**
 * Live job state. Uses Server-Sent Events and falls back to polling if SSE fails
 * (some proxies buffer event streams).
 */
export function useJob(jobId: string | null, pollMs = 1500) {
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [transport, setTransport] = useState<'sse' | 'poll' | null>(null);

  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    let timer: number | undefined;
    let source: EventSource | null = null;

    const poll = async () => {
      try {
        const j = await api.getJob(jobId);
        if (stopped) return;
        setJob(j);
        setError(null);
        if (TERMINAL_JOB_STATES.includes(j.status)) return;
      } catch (e) {
        if (!stopped) setError((e as Error).message);
      }
      if (!stopped) timer = window.setTimeout(poll, pollMs);
    };

    if (typeof EventSource !== 'undefined') {
      setTransport('sse');
      source = new EventSource(api.jobEventsUrl(jobId));
      source.addEventListener('progress', (e) => {
        const j = JSON.parse((e as MessageEvent<string>).data) as Job;
        setJob(j);
        if (TERMINAL_JOB_STATES.includes(j.status)) source?.close();
      });
      source.addEventListener('done', () => source?.close());
      source.onerror = () => {
        source?.close();
        if (!stopped) {
          setTransport('poll');
          void poll();
        }
      };
    } else {
      setTransport('poll');
      void poll();
    }

    return () => {
      stopped = true;
      source?.close();
      if (timer) window.clearTimeout(timer);
    };
  }, [jobId, pollMs]);

  return { job, setJob, error, transport };
}
