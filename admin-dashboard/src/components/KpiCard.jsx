export default function KpiCard({ label, value, accent }) {
  return (
    <article className={`kpi-card kpi-card--${accent}`}>
      <p>{label}</p>
      <strong>{value}</strong>
    </article>
  );
}
