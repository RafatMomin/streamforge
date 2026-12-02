import type { ButtonHTMLAttributes, HTMLAttributes, ReactNode } from 'react';

import { cx } from '../lib/cx';
import type { JobStatus, VideoStatus } from '../lib/types';

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger';

export function Button({
  variant = 'secondary',
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  const styles: Record<Variant, string> = {
    primary: 'bg-brand-500 text-ink-950 hover:bg-brand-400 font-semibold',
    secondary: 'bg-ink-800 text-ink-100 hover:bg-ink-700 border border-ink-700',
    ghost: 'text-ink-300 hover:text-ink-100 hover:bg-ink-800',
    danger: 'bg-red-500/10 text-red-300 hover:bg-red-500/20 border border-red-500/30',
  };
  return (
    <button
      type="button"
      className={cx(
        'inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-2 text-sm transition',
        'disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-500',
        styles[variant],
        className,
      )}
      {...props}
    />
  );
}

const STATUS_STYLES: Record<string, string> = {
  READY: 'bg-emerald-500/15 text-emerald-300 ring-emerald-500/30',
  FAILED: 'bg-red-500/15 text-red-300 ring-red-500/30',
  CANCELLED: 'bg-ink-700/60 text-ink-300 ring-ink-600',
  UPLOADED: 'bg-sky-500/15 text-sky-300 ring-sky-500/30',
  UPLOADING: 'bg-sky-500/15 text-sky-300 ring-sky-500/30',
  QUEUED: 'bg-amber-500/15 text-amber-300 ring-amber-500/30',
};

export function StatusBadge({ status }: { status: JobStatus | VideoStatus }) {
  const style = STATUS_STYLES[status] ?? 'bg-violet-500/15 text-violet-300 ring-violet-500/30';
  const pulsing = !(status in STATUS_STYLES) || status === 'QUEUED';
  return (
    <span
      className={cx(
        'inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide ring-1 ring-inset',
        style,
      )}
    >
      {pulsing && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />}
      {status}
    </span>
  );
}

export function ProgressBar({ value, label }: { value: number; label?: string }) {
  const pct = Math.max(0, Math.min(100, value));
  return (
    <div
      role="progressbar"
      aria-valuenow={Math.round(pct)}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={label ?? 'Progress'}
      className="h-2 w-full overflow-hidden rounded-full bg-ink-800"
    >
      <div
        className="h-full rounded-full bg-gradient-to-r from-brand-600 to-brand-400 transition-[width] duration-500"
        style={{ width: `${pct}%` }}
      />
    </div>
  );
}

export function Card({ children, className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cx('rounded-xl border border-ink-800 bg-ink-900/80 shadow-sm', className)}
      {...rest}
    >
      {children}
    </div>
  );
}

export function Spinner({ label = 'Loading' }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-3 py-16 text-ink-400" role="status">
      <span className="h-5 w-5 animate-spin rounded-full border-2 border-ink-600 border-t-brand-500" />
      <span className="text-sm">{label}…</span>
    </div>
  );
}

export function EmptyState({
  title,
  body,
  action,
}: {
  title: string;
  body?: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-ink-700 px-6 py-16 text-center">
      <p className="text-base font-medium text-ink-100">{title}</p>
      {body && <p className="mt-1 max-w-md text-sm text-ink-400">{body}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div
      role="alert"
      className="flex flex-col items-start gap-3 rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-200 sm:flex-row sm:items-center sm:justify-between"
    >
      <span>{message}</span>
      {onRetry && (
        <Button variant="danger" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}
