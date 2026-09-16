/**
 * Explicit placeholder for a metric the platform cannot currently report.
 *
 * Used instead of hiding the section entirely, so an administrator can see
 * that the capability was considered and know exactly what would be required
 * to enable it. It never renders a number.
 */
export default function Unavailable({ title, reason, requires }) {
  return (
    <div className="unavailable">
      <div className="unavailable-title">
        {title}
        <span className="unavailable-badge">Not available</span>
      </div>
      <p className="unavailable-text">{reason}</p>
      {requires ? (
        <p className="unavailable-text">
          <strong>Would require:</strong> {requires}
        </p>
      ) : null}
    </div>
  );
}
