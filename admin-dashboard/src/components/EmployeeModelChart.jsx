import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import ChartTooltip from "./ChartTooltip";
import { foldModelSeries, modelColor, OTHER_LABEL } from "../modelUsage";

const integerFormatter = new Intl.NumberFormat("en-US");

/**
 * Stacked request mix per employee. The five busiest models keep their own
 * hue (fixed order, never cycled); everything else folds into "Other".
 * A legend is always present because there is more than one series.
 */
export default function EmployeeModelChart({ users, models, dark = false }) {
  const { series, data, folded } = foldModelSeries(users, models);
  const rows = data.filter((row) => series.some((key) => row[key] > 0));

  return (
    <article className="console-panel">
      <div className="console-panel-head">
        <div>
          <h2>Model mix by employee</h2>
          <p>
            Successful requests per employee, split by the final model that answered.
            {folded.length > 0
              ? ` The ${folded.length} least-used model${folded.length === 1 ? " is" : "s are"} grouped as “Other”.`
              : ""}
          </p>
        </div>
        <span className="panel-tag">{series.length} series</span>
      </div>

      {rows.length === 0 ? (
        <div className="console-empty">
          <span className="console-empty-title">No model usage yet</span>
          <span className="console-empty-text">Per-employee model mix appears once requests are recorded.</span>
        </div>
      ) : (
        <>
          <div className="chart-legend" aria-label="Series">
            {series.map((key, index) => (
              <span className="chart-legend-item" key={key}>
                <span
                  className="chart-legend-swatch"
                  style={{ background: key === OTHER_LABEL ? modelColor(99, dark) : modelColor(index, dark) }}
                />
                {key}
              </span>
            ))}
          </div>
          <div className="chart-container" style={{ paddingTop: 0 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={rows} margin={{ top: 8, right: 12, left: 0, bottom: 20 }} barCategoryGap="30%">
                <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
                <XAxis
                  dataKey="name"
                  axisLine={{ stroke: "var(--chart-axis)" }}
                  tickLine={false}
                  tick={{ fill: "var(--chart-tick)", fontSize: 11.5 }}
                  interval={0}
                  angle={rows.length > 6 ? -22 : 0}
                  textAnchor={rows.length > 6 ? "end" : "middle"}
                  height={rows.length > 6 ? 62 : 28}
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
                {series.map((key, index) => (
                  <Bar
                    key={key}
                    dataKey={key}
                    name={key}
                    stackId="requests"
                    fill={key === OTHER_LABEL ? modelColor(99, dark) : modelColor(index, dark)}
                    stroke="var(--ctc-surface)"
                    strokeWidth={2}
                    maxBarSize={44}
                    isAnimationActive={false}
                  />
                ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
        </>
      )}
    </article>
  );
}
