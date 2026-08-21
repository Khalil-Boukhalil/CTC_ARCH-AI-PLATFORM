import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { buildEmployeeModelChartData, modelColor } from "../modelUsage";

const integerFormatter = new Intl.NumberFormat("en-US");

export default function EmployeeModelChart({ users, models }) {
  const data = buildEmployeeModelChartData(users, models);

  return (
    <article className="panel chart-panel chart-panel--wide">
      <div className="panel-heading">
        <div>
          <h2>Model Usage by Employee</h2>
          <p>Successful request mix by final model; each color is a discovered model.</p>
        </div>
      </div>

      <div className="chart-container">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 8, right: 12, left: 4, bottom: 24 }}>
            <CartesianGrid stroke="#e3e8ef" strokeDasharray="3 3" vertical={false} />
            <XAxis
              dataKey="name"
              axisLine={{ stroke: "#aeb9c6" }}
              tickLine={false}
              tick={{ fill: "#5e6d7e", fontSize: 12 }}
              interval={0}
              angle={-18}
              textAnchor="end"
              height={58}
            />
            <YAxis
              allowDecimals={false}
              axisLine={false}
              tickLine={false}
              tick={{ fill: "#5e6d7e", fontSize: 12 }}
              tickFormatter={(value) => integerFormatter.format(value)}
              width={56}
            />
            <Tooltip
              cursor={{ fill: "#edf2f7" }}
              formatter={(value, name) => [integerFormatter.format(value), name]}
              contentStyle={{
                border: "1px solid #d6dee8",
                borderRadius: "8px",
                boxShadow: "0 8px 24px rgba(20, 39, 63, 0.1)",
              }}
            />
            <Legend verticalAlign="top" align="right" iconType="square" />
            {models.map((model, index) => (
              <Bar
                key={model.model}
                dataKey={model.model}
                stackId="requests"
                fill={modelColor(index)}
                maxBarSize={64}
                isAnimationActive={false}
              />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </article>
  );
}

