import { useState } from 'react';

import { useResource } from '../../hooks/useResource';
import { api, errorMessage } from '../../lib/api';
import { cx } from '../../lib/cx';

export function NetworkPanel() {
  const { data, error, loading, setData } = useResource(() => api.getNetwork(), []);
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const apply = async (preset: string) => {
    setBusy(preset);
    setActionError(null);
    try {
      setData(await api.setNetwork(preset));
    } catch (e) {
      setActionError(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="rounded-xl border border-amber-500/25 bg-amber-500/[0.04] p-4">
      <div className="mb-1 flex items-center gap-2">
        <h3 className="text-sm font-medium">Network simulation</h3>
        <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-300">
          Demo
        </span>
      </div>
      <p className="mb-3 text-xs text-ink-400">
        Throttles the media path (nginx → Toxiproxy → storage) for every viewer of this stack, so
        you can watch ABR react without DevTools. Limits apply per connection.
      </p>
      {loading ? (
        <p className="text-xs text-ink-400">Checking Toxiproxy…</p>
      ) : error || !data ? (
        <p className="text-xs text-red-300">Unavailable: {error}</p>
      ) : !data.enabled ? (
        <p className="text-xs text-ink-400">Disabled (set TOXIPROXY_ENABLED=true).</p>
      ) : (
        <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Network preset">
          {data.presets.map((p) => (
            <button
              key={p.id}
              type="button"
              role="radio"
              aria-checked={data.active === p.id}
              disabled={busy !== null}
              onClick={() => apply(p.id)}
              data-testid={`net-${p.id}`}
              className={cx(
                'rounded-lg border px-3 py-1.5 text-xs transition disabled:opacity-60',
                data.active === p.id
                  ? 'border-amber-400 bg-amber-400/15 text-amber-200'
                  : 'border-ink-700 bg-ink-850 text-ink-300 hover:text-ink-100',
              )}
            >
              {busy === p.id ? 'Applying…' : p.label}
            </button>
          ))}
        </div>
      )}
      {actionError && <p className="mt-2 text-xs text-red-300">{actionError}</p>}
    </div>
  );
}
