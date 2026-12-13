"use client";

// Chart conventions (validated with the dataviz palette validator on the navy surface):
// thin marks, 2px lines, rounded bar ends, recessive grid, one y-axis, tooltip on every chart,
// status colours only for severity/status and always paired with a text label/legend.
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { SEV_COLOR } from "@/lib/format";

const AXIS = { stroke: "#6f7d96", fontSize: 11, tickLine: false, axisLine: { stroke: "#1e2a44" } } as const;
const GRID = { stroke: "#1e2a44", strokeDasharray: "3 4", vertical: false } as const;

export function ChartTooltip(props: { active?: boolean; payload?: { name?: string; value?: number | string; color?: string; payload?: Record<string, unknown> }[]; label?: string | number; extra?: (p: Record<string, unknown>) => string | undefined }) {
  const { active, payload, label, extra } = props;
  if (!active || !payload?.length) return null;
  const note = extra && payload[0]?.payload ? extra(payload[0].payload) : undefined;
  return (
    <div className="rounded-lg border border-line-strong bg-ink-850 px-3 py-2 text-xs shadow-xl">
      {label !== undefined && <div className="mb-1 font-medium text-text">{label}</div>}
      {payload.map((p, i) => (
        <div key={i} className="flex items-center gap-2 text-text-2">
          <span className="h-2 w-2 rounded-sm" style={{ background: p.color }} aria-hidden />
          <span>{p.name}</span><span className="ml-auto pl-3 font-medium tabular-nums text-text">{p.value}</span>
        </div>
      ))}
      {note && <div className="mt-1 max-w-56 text-text-3">{note}</div>}
    </div>
  );
}

export function TrendLine({ data, xKey, yKey, name, color = "#22d3ee", domain = [0, 100], height = 220, extra }: {
  data: Record<string, unknown>[]; xKey: string; yKey: string; name: string; color?: string; domain?: [number, number]; height?: number;
  extra?: (p: Record<string, unknown>) => string | undefined;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -12 }}>
        <CartesianGrid {...GRID} />
        <XAxis dataKey={xKey} {...AXIS} />
        <YAxis domain={domain} {...AXIS} />
        <Tooltip content={<ChartTooltip extra={extra} />} cursor={{ stroke: "#2c3b5c" }} />
        <Line type="monotone" dataKey={yKey} name={name} stroke={color} strokeWidth={2} dot={{ r: 4, strokeWidth: 2, stroke: "#0d1528", fill: color }} activeDot={{ r: 5 }} />
      </LineChart>
    </ResponsiveContainer>
  );
}

/** Horizontal bars where each category carries its own (status) colour and a text label on the axis. */
export function CategoryBars({ data, height = 200, colors, name = "Count" }: { data: { name: string; value: number }[]; height?: number; colors: Record<string, string>; name?: string }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 28, bottom: 0, left: 8 }} barCategoryGap={6}>
        <CartesianGrid {...GRID} horizontal={false} vertical />
        <XAxis type="number" allowDecimals={false} {...AXIS} />
        <YAxis type="category" dataKey="name" width={130} {...AXIS} />
        <Tooltip content={<ChartTooltip />} cursor={{ fill: "rgba(255,255,255,0.03)" }} />
        <Bar dataKey="value" name={name} radius={[0, 4, 4, 0]} maxBarSize={18} label={{ position: "right", fill: "#a3b0c7", fontSize: 11 }}>
          {data.map((d) => <Cell key={d.name} fill={colors[d.name] ?? "#94a3b8"} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Stacked weekly bars by severity (status palette + legend). */
export function SeverityTimeline({ data, height = 220 }: { data: Record<string, string | number>[]; height?: number }) {
  const levels = ["Critical", "High", "Medium", "Low", "Informational"].filter((l) => data.some((d) => d[l]));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -18 }}>
        <CartesianGrid {...GRID} />
        <XAxis dataKey="week" {...AXIS} tickFormatter={(w: string) => w.slice(5)} />
        <YAxis allowDecimals={false} {...AXIS} />
        <Tooltip content={<ChartTooltip />} cursor={{ fill: "rgba(255,255,255,0.03)" }} />
        <Legend iconType="square" iconSize={8} wrapperStyle={{ fontSize: 11, color: "#a3b0c7" }} />
        {levels.map((l, i) => (
          <Bar key={l} dataKey={l} stackId="s" fill={SEV_COLOR[l]} stroke="#0d1528" strokeWidth={1}
            radius={i === levels.length - 1 ? [4, 4, 0, 0] : [0, 0, 0, 0]} maxBarSize={26} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Grouped bars per jurisdiction (validated categorical slots US=blue, IN=orange). */
export function JurisdictionBars({ data, keys, height = 220 }: { data: Record<string, string | number>[]; keys: { key: string; name: string; color: string }[]; height?: number }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -18 }}>
        <CartesianGrid {...GRID} />
        <XAxis dataKey="label" {...AXIS} />
        <YAxis allowDecimals={false} {...AXIS} />
        <Tooltip content={<ChartTooltip />} cursor={{ fill: "rgba(255,255,255,0.03)" }} />
        <Legend iconType="square" iconSize={8} wrapperStyle={{ fontSize: 11, color: "#a3b0c7" }} />
        {keys.map((k) => <Bar key={k.key} dataKey={k.key} name={k.name} fill={k.color} radius={[4, 4, 0, 0]} maxBarSize={22} />)}
      </BarChart>
    </ResponsiveContainer>
  );
}

const BAND_BG = (s: number) => (s >= 16 ? SEV_COLOR.Critical : s >= 10 ? SEV_COLOR.High : s >= 5 ? SEV_COLOR.Moderate : SEV_COLOR.Low);

/** 5×5 likelihood × impact heatmap. Cell tint = risk band of L×I; number = count of risks. */
export function RiskHeatmap({ grid, title }: { grid: number[][]; title: string }) {
  return (
    <figure aria-label={title}>
      <div className="flex gap-2">
        <div className="flex w-5 items-center justify-center">
          <span className="-rotate-90 whitespace-nowrap text-[11px] uppercase tracking-wider text-text-3">Likelihood</span>
        </div>
        <div className="flex-1">
          <div className="grid grid-cols-[1.5rem_repeat(5,1fr)] gap-0.5">
            {[5, 4, 3, 2, 1].map((L) => (
              <div key={L} className="contents">
                <div className="grid place-items-center text-[11px] text-text-3">{L}</div>
                {[1, 2, 3, 4, 5].map((I) => {
                  const n = grid[L - 1]?.[I - 1] ?? 0;
                  const c = BAND_BG(L * I);
                  return (
                    <div key={I} title={`Likelihood ${L} × Impact ${I} = ${L * I}: ${n} risk(s)`}
                      className="grid aspect-[1.6] place-items-center rounded-[4px] text-sm font-semibold tabular-nums"
                      style={{ background: `${c}${n ? "55" : "18"}`, color: n ? "#fff" : "#6f7d96", outline: n ? `1px solid ${c}` : undefined }}>
                      {n || "·"}
                    </div>
                  );
                })}
              </div>
            ))}
            <div />
            {[1, 2, 3, 4, 5].map((I) => <div key={I} className="pt-1 text-center text-[11px] text-text-3">{I}</div>)}
          </div>
          <div className="mt-1 text-center text-[11px] uppercase tracking-wider text-text-3">Impact</div>
        </div>
      </div>
      <figcaption className="mt-2 flex flex-wrap gap-3 text-[11px] text-text-3">
        {[["Low", "1–4"], ["Moderate", "5–9"], ["High", "10–15"], ["Critical", "16–25"]].map(([l, r]) => (
          <span key={l} className="flex items-center gap-1"><span className="h-2 w-2 rounded-sm" style={{ background: SEV_COLOR[l] }} />{l} ({r})</span>
        ))}
      </figcaption>
    </figure>
  );
}
