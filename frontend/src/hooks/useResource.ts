import { useCallback, useEffect, useRef, useState } from 'react';

import { errorMessage } from '../lib/api';

/** Load data, expose loading/error state, optionally refresh on an interval. */
export function useResource<T>(
  load: () => Promise<T>,
  deps: unknown[],
  opts: { refreshMs?: number | ((data: T | null) => number | null) } = {},
) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const loadRef = useRef(load);
  loadRef.current = load;
  const optsRef = useRef(opts);
  optsRef.current = opts;

  const reload = useCallback(async () => {
    try {
      const d = await loadRef.current();
      setData(d);
      setError(null);
      return d;
    } catch (e) {
      setError(errorMessage(e));
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let timer: number | undefined;
    let stopped = false;
    setLoading(true);
    const tick = async () => {
      const d = await reload();
      if (stopped) return;
      const r = optsRef.current.refreshMs;
      const ms = typeof r === 'function' ? r(d) : r;
      if (ms) timer = window.setTimeout(tick, ms);
    };
    void tick();
    return () => {
      stopped = true;
      if (timer) window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, loading, reload, setData };
}
