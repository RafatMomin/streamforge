import { autoLabel, type QualityLevel } from '../../player/types';
import { cx } from '../../lib/cx';

export interface QualitySelectorProps {
  levels: QualityLevel[];
  auto: boolean;
  /** Level currently rendering (shown as "Auto (720p)"). */
  playingLevel: number;
  selectedLevel: number;
  onSelectLevel: (index: number) => void;
  onAuto: () => void;
}

export function QualitySelector({
  levels,
  auto,
  playingLevel,
  selectedLevel,
  onSelectLevel,
  onAuto,
}: QualitySelectorProps) {
  const sorted = [...levels].sort((a, b) => b.height - a.height);
  return (
    <div role="radiogroup" aria-label="Quality" className="flex flex-wrap gap-1.5">
      <Option active={auto} onClick={onAuto} testId="quality-auto">
        {autoLabel(levels, playingLevel)}
      </Option>
      {sorted.map((l) => (
        <Option
          key={l.index}
          active={!auto && selectedLevel === l.index}
          onClick={() => onSelectLevel(l.index)}
          testId={`quality-${l.label}`}
          hint={`${Math.round(l.bitrate / 1000)} kbps`}
        >
          {l.label}
        </Option>
      ))}
    </div>
  );
}

function Option({
  active,
  onClick,
  children,
  hint,
  testId,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
  hint?: string;
  testId: string;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={active}
      title={hint}
      onClick={onClick}
      data-testid={testId}
      className={cx(
        'rounded-lg border px-3 py-1.5 text-sm transition',
        active
          ? 'border-brand-500 bg-brand-500/15 text-brand-400'
          : 'border-ink-700 bg-ink-850 text-ink-300 hover:border-ink-600 hover:text-ink-100',
      )}
    >
      {children}
    </button>
  );
}
