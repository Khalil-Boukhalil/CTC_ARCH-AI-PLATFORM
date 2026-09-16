const numberFormatter = new Intl.NumberFormat("en-US");

/**
 * A compact ranked list with proportional bars.
 *
 * Deliberately CSS rather than a chart: for a handful of models or providers
 * this reads faster than a bar chart and costs nothing to render.
 *
 * `items`: [{ key, name, value, meta, tone }]
 */
export default function MeterList({ items, emptyTitle, emptyText, formatValue }) {
  if (!items.length) {
    return (
      <div className="console-empty">
        <span className="console-empty-title">{emptyTitle}</span>
        <span className="console-empty-text">{emptyText}</span>
      </div>
    );
  }

  const max = Math.max(...items.map((item) => item.value), 0);
  const format = formatValue || ((value) => numberFormatter.format(value));

  return (
    <div>
      {items.map((item) => (
        <div className="meter-row" key={item.key}>
          <span className="meter-name">{item.name}</span>
          <span className="meter-value">{format(item.value)}</span>
          <span className="meter-track">
            <span
              className="meter-fill"
              data-tone={item.tone}
              style={{ width: max > 0 ? `${(item.value / max) * 100}%` : "0%" }}
            />
          </span>
          {item.meta ? <span className="meter-meta">{item.meta}</span> : null}
        </div>
      ))}
    </div>
  );
}
