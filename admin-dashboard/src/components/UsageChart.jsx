import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import ChartTooltip from "./ChartTooltip";

const integerFormatter = new Intl.NumberFormat("en-US");

/**
 * Single-measure ranked bar chart. One series, one colour; identity is carried
 * by the category axis, so no legend is needed.
 */
export default function UsageChart({ title, subtitle, data, dataKey, seriesName, color }) {
  const fill = color || "var(--chart-1)";
  return (
    <article className="console-panel">
      <div className="console-panel-head">
        <div>
          <h2>{title}</h2>
          <p>{subtitle}</p>
        </div>
      </div>

      {data.length === 0 ? (
        <div className="console-empty">
          <span className="console-empty-title">No data yet</span>
          <span className="console-empty-text">This chart fills in once requests are recorded.</span>
        </div>
      ) : (
        <div className="chart-container">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 20 }} barCategoryGap="28%">
              <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
              <XAxis
                dataKey="name"
                axisLine={{ stroke: "var(--chart-axis)" }}
                tickLine={false}
                tick={{ fill: "var(--chart-tick)", fontSize: 11.5 }}
                interval={0}
                angle={data.length > 6 ? -22 : 0}
                textAnchor={data.length > 6 ? "end" : "middle"}
                height={data.length > 6 ? 62 : 28}
              />
              <YAxis
                allowDecimals={false}
                axisLine={false}
                tickLine={false}
                tick={{ fill: "var(--chart-tick)", fontSize: 11.5 }}
                tickFormatter={(value) => integerFormatter.format(value)}
                width={54}
              />
              <Tooltip cursor={{ fill: "var(--chart-hover)" }} content={<ChartTooltip />} />
              <Bar
                dataKey={dataKey}
                name={seriesName || title}
                fill={fill}
                radius={[4, 4, 0, 0]}
                maxBarSize={40}
                isAnimationActive={false}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </article>
  );
}
