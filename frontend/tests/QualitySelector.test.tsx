import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { QualitySelector } from '../src/components/player/QualitySelector';
import { autoLabel, type QualityLevel } from '../src/player/types';

const LEVELS: QualityLevel[] = [
  { index: 0, width: 640, height: 360, bitrate: 800_000, label: '360p' },
  { index: 1, width: 854, height: 480, bitrate: 1_400_000, label: '480p' },
  { index: 2, width: 1280, height: 720, bitrate: 2_800_000, label: '720p' },
  { index: 3, width: 1920, height: 1080, bitrate: 5_000_000, label: '1080p' },
];

/** Wires the selector the same way WatchPage does, with a spy "player" behind it. */
function Harness({ playing = 2, setLevel = vi.fn(), setAuto = vi.fn() }) {
  const [auto, setAutoState] = useState(true);
  const [selected, setSelected] = useState(-1);
  return (
    <QualitySelector
      levels={LEVELS}
      auto={auto}
      playingLevel={playing}
      selectedLevel={selected}
      onSelectLevel={(i) => {
        setLevel(i);
        setSelected(i);
        setAutoState(false);
      }}
      onAuto={() => {
        setAuto();
        setSelected(-1);
        setAutoState(true);
      }}
    />
  );
}

describe('QualitySelector', () => {
  it('lists Auto plus every rendition, highest first', () => {
    render(<Harness />);
    const options = screen.getAllByRole('radio').map((b) => b.textContent);
    expect(options).toEqual(['Auto (720p)', '1080p', '720p', '480p', '360p']);
  });

  it('shows the rendition currently playing inside the Auto label', () => {
    const { rerender } = render(<Harness playing={0} />);
    expect(screen.getByTestId('quality-auto')).toHaveTextContent('Auto (360p)');
    rerender(<Harness playing={3} />);
    expect(screen.getByTestId('quality-auto')).toHaveTextContent('Auto (1080p)');
  });

  it('starts in Auto', () => {
    render(<Harness />);
    expect(screen.getByTestId('quality-auto')).toHaveAttribute('aria-checked', 'true');
  });

  it('manual selection locks the level and Auto re-enables ABR', async () => {
    const setLevel = vi.fn();
    const setAuto = vi.fn();
    render(<Harness setLevel={setLevel} setAuto={setAuto} />);

    await userEvent.click(screen.getByTestId('quality-480p'));
    expect(setLevel).toHaveBeenCalledWith(1);
    expect(screen.getByTestId('quality-480p')).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByTestId('quality-auto')).toHaveAttribute('aria-checked', 'false');

    await userEvent.click(screen.getByTestId('quality-auto'));
    expect(setAuto).toHaveBeenCalledOnce();
    expect(screen.getByTestId('quality-auto')).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByTestId('quality-480p')).toHaveAttribute('aria-checked', 'false');
  });

  it('autoLabel falls back to plain Auto before playback starts', () => {
    expect(autoLabel(LEVELS, -1)).toBe('Auto');
    expect(autoLabel([], 0)).toBe('Auto');
  });
});
