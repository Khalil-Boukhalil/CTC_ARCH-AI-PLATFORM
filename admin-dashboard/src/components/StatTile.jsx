/**
 * A single executive metric.
 *
 * `value` must already be a formatted string derived from a backend response.
 * When a metric genuinely has no backing data, pass `unavailable` so the tile
 * says so instead of rendering a zero that a manager would read as a fact.
 */
export default function StatTile({ label, value, note, accent, unavailable = false }) {
  return (
    <article className="stat" data-accent={accent}>
      <p className="stat-label">{label}</p>
      <strong className={`stat-value${unavailable ? " stat-value--muted" : ""}`}>
        {unavailable ? "Not available" : value}
      </strong>
      {note ? <p className="stat-note">{note}</p> : null}
    </article>
  );
}
