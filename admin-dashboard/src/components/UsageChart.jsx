import {
  Bar,
  BarChart,
  Cell,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const integerFormatter = new Intl.NumberFormat("en-US");

export default function UsageChart({ title, subtitle, data, dataKey, color, colors = [] }) {
  return (
    <article className="panel chart-panel">
      <div className="panel-heading">
        <div>
          <h2>{title}</h2>
          <p>{subtitle}</p>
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
              formatter={(value) => integerFormatter.format(value)}
              contentStyle={{
                border: "1px solid #d6dee8",
                borderRadius: "8px",
                boxShadow: "0 8px 24px rgba(20, 39, 63, 0.1)",
              }}
            />
            <Bar
              dataKey={dataKey}
              fill={color}
              radius={[5, 5, 0, 0]}
              maxBarSize={54}
              isAnimationActive={false}
            >
              {colors.map((cellColor, index) => (
                <Cell key={`${cellColor}-${index}`} fill={cellColor} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </article>
  );
}
