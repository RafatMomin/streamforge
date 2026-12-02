import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import type { SwitchMarker, TimelinePoint } from '../../player/usePlayer';

const axis = { stroke: '#56637a', fontSize: 11, tickLine: false };
const tooltipStyle = {
  contentStyle: {
    background: '#0c0f15',
    border: '1px solid #222a37',
    borderRadius: 8,
    fontSize: 12,
  },
  labelFormatter: (t: number) => `t = ${Number(t).toFixed(1)}s`,
};

export function LiveCharts({
  timeline,
  switches,
  maxLadderKbps = 0,
}: {
  timeline: TimelinePoint[];
  switches: SwitchMarker[];
  maxLadderKbps?: number;
}) {
  const t0 = timeline[0]?.t ?? 0;
  const markers = switches.filter((s) => s.t >= t0);
  // On a fast link the bandwidth estimate can be 100x the top rendition (e.g. 700 Mbps on
  // localhost), which would flatten the bitrate line. Cap the axis relative to the ladder.
  const topBitrate = Math.max(1000, maxLadderKbps, ...timeline.map((p) => p.bitrateKbps));
  const bitrateCap = Math.ceil((topBitrate * 2.5) / 1000) * 1000;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <ChartCard title="Bitrate (kbps)" legend="selected video bitrate · network estimate">
        <ResponsiveContainer width="100%" height={200}>
          <LineChart data={timeline} margin={{ top: 8, right: 12, bottom: 0, left: -8 }}>
            <CartesianGrid stroke="#161b25" vertical={false} />
            <XAxis
              dataKey="t"
              type="number"
              domain={['dataMin', 'dataMax']}
              tickFormatter={(v: number) => `${Math.round(v)}s`}
              {...axis}
            />
            <YAxis {...axis} width={56} domain={[0, bitrateCap]} allowDataOverflow />
            <Tooltip {...tooltipStyle} />
            {markers.map((m) => (
              <ReferenceLine
                key={m.t}
                x={m.t}
                stroke="#f59e0b"
                strokeDasharray="3 3"
                label={{ value: `${m.height}p`, fill: '#f59e0b', fontSize: 10, position: 'top' }}
              />
            ))}
            <Line
              type="stepAfter"
              dataKey="bitrateKbps"
              name="Video bitrate"
              stroke="#2dd4bf"
              strokeWidth={2}
              dot={false}
              isAnimationActive={false}
            />
            <Line
              type="monotone"
              dataKey="bandwidthKbps"
              name="Bandwidth estimate"
              stroke="#8b5cf6"
              strokeWidth={1.5}
              strokeOpacity={0.7}
              dot={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </ChartCard>
      <ChartCard title="Buffer level (s)" legend="seconds buffered ahead of the playhead">
        <ResponsiveContainer width="100%" height={200}>
          <LineChart data={timeline} margin={{ top: 8, right: 12, bottom: 0, left: -8 }}>
            <CartesianGrid stroke="#161b25" vertical={false} />
            <XAxis
              dataKey="t"
              type="number"
              domain={['dataMin', 'dataMax']}
              tickFormatter={(v: number) => `${Math.round(v)}s`}
              {...axis}
            />
            <YAxis {...axis} width={40} />
            <Tooltip {...tooltipStyle} />
            {markers.map((m) => (
              <ReferenceLine key={m.t} x={m.t} stroke="#f59e0b" strokeDasharray="3 3" />
            ))}
            <Line
              type="monotone"
              dataKey="bufferSec"
              name="Buffer"
              stroke="#38bdf8"
              strokeWidth={2}
              dot={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </ChartCard>
    </div>
  );
}

function ChartCard({
  title,
  legend,
  children,
}: {
  title: string;
  legend: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-ink-800 bg-ink-900/80 p-4">
      <div className="mb-2 flex items-baseline justify-between">
        <h3 className="text-sm font-medium">{title}</h3>
        <span className="text-[11px] text-ink-400">{legend}</span>
      </div>
      {children}
    </div>
  );
}
