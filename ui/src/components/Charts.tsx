import React from "react";

interface BarChartProps {
  data: Array<{ date: string; unlock_secs: number; unlocks: number; blocked: number }>;
}

export const DailyUnlockedChart: React.FC<BarChartProps> = ({ data }) => {
  const maxVal = Math.max(60, ...data.map((d) => d.unlock_secs));
  const height = 148;
  const barW = 28;
  const gap = 14;
  const width = data.length * (barW + gap) + 12;

  return (
    <div style={{ overflowX: "auto" }}>
      <svg width="100%" viewBox={`0 0 ${width} ${height + 28}`} style={{ display: "block", minWidth: 520 }}>
        {[0, 0.5, 1].map((frac) => {
          const y = height - frac * (height - 16) - 4;
          return (
            <line
              key={frac}
              x1={0}
              x2={width}
              y1={y}
              y2={y}
              stroke="#262b30"
              strokeWidth={1}
            />
          );
        })}
        {data.map((d, i) => {
          const x = 6 + i * (barW + gap);
          const barH = Math.max(d.unlock_secs > 0 ? 4 : 1, (d.unlock_secs / maxVal) * (height - 20));
          const y = height - 4 - barH;
          const lbl = d.date.slice(5);
          return (
            <g key={d.date}>
              <rect
                x={x}
                y={y}
                width={barW}
                height={barH}
                rx={2}
                fill={d.unlock_secs > 0 ? "#E5A033" : "#23282D"}
              >
                <title>{`${d.date}: ${Math.round(d.unlock_secs / 60)}m ${d.unlock_secs % 60}s (${d.unlocks} unlocks, ${d.blocked} blocked)`}</title>
              </rect>
              <text
                x={x + barW / 2}
                y={height + 16}
                textAnchor="middle"
                fill="#68707A"
                fontSize="10"
                fontFamily="Red Hat Mono, monospace"
              >
                {i % 2 === 0 ? lbl : ""}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
};

interface HeatmapProps {
  hourlyBlocked: number[];
  hourlyUnlocks: number[];
}

export const HourlyHeatmap: React.FC<HeatmapProps> = ({ hourlyBlocked, hourlyUnlocks }) => {
  const combined = hourlyBlocked.map((b, i) => b + hourlyUnlocks[i] * 2);
  const maxVal = Math.max(1, ...combined);

  return (
    <div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(24, minmax(0, 1fr))", gap: 4 }}>
        {combined.map((val, hr) => {
          const intensity = val / maxVal;
          const bg =
            val === 0
              ? "#16191C"
              : intensity > 0.66
              ? "#E2554A"
              : intensity > 0.33
              ? "#E5A033"
              : "#3B280A";
          return (
            <div key={hr} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 5 }}>
              <div
                title={`${String(hr).padStart(2, "0")}:00 — ${hourlyBlocked[hr]} blocked, ${hourlyUnlocks[hr]} unlocks`}
                style={{
                  width: "100%",
                  height: 36,
                  borderRadius: 2,
                  background: bg,
                  border: "1px solid #262B30",
                }}
              />
              <span className="mono" style={{ fontSize: 9.5, color: "var(--text-muted)" }}>
                {hr % 3 === 0 ? String(hr).padStart(2, "0") : ""}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
};
