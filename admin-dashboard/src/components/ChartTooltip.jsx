const integerFormatter = new Intl.NumberFormat("en-US");

/**
 * Shared Recharts tooltip: title row plus one line per series, values in
 * tabular numerals, text in text tokens (never the series colour).
 */
export default function ChartTooltip({ active, payload, label, formatValue }) {
  if (!active || !payload?.length) return null;
  const format = formatValue || ((value) => integerFormatter.format(value));
  return (
    <div className="chart-tooltip" role="status">
      <div className="chart-tooltip-title">{label}</div>
      {payload.map((entry) => (
        <div className="chart-tooltip-row" key={entry.dataKey}>
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <span className="chart-legend-swatch" style={{ background: entry.color }} />
            {entry.name}
          </span>
          <strong>{format(entry.value)}</strong>
        </div>
      ))}
    </div>
  );
}
