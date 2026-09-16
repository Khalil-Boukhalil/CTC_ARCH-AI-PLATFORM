import { useMemo, useState } from "react";

const numberFormatter = new Intl.NumberFormat("en-US");
const percentFormatter = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });
const costFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 6,
});

const COLUMNS = [
  { id: "model", label: "Model", numeric: false },
  { id: "providers", label: "Provider", numeric: false },
  { id: "requests", label: "Requests", numeric: true },
  { id: "request_percentage", label: "Share", numeric: true },
  { id: "input_tokens", label: "Input tokens", numeric: true },
  { id: "output_tokens", label: "Output tokens", numeric: true },
  { id: "total_tokens", label: "Total tokens", numeric: true },
  { id: "cost", label: "Cost", numeric: true },
];

/** Per-model totals, sortable client-side over data already fetched. */
export default function ModelUsageTable({ models }) {
  const [sort, setSort] = useState({ column: "requests", direction: "desc" });

  const rows = useMemo(() => {
    const factor = sort.direction === "asc" ? 1 : -1;
    return [...models].sort((a, b) => {
      const left = sort.column === "providers" ? a.providers.join(",") : a[sort.column];
      const right = sort.column === "providers" ? b.providers.join(",") : b[sort.column];
      if (typeof left === "number" && typeof right === "number") return (left - right) * factor;
      return String(left ?? "").localeCompare(String(right ?? ""), undefined, { sensitivity: "base" }) * factor;
    });
  }, [models, sort]);

  const toggleSort = (column) =>
    setSort((current) =>
      current.column === column
        ? { column, direction: current.direction === "asc" ? "desc" : "asc" }
        : { column, direction: COLUMNS.find((c) => c.id === column)?.numeric ? "desc" : "asc" },
    );

  const ariaSort = (column) =>
    sort.column === column ? (sort.direction === "asc" ? "ascending" : "descending") : "none";

  return (
    <article className="console-panel">
      <div className="console-panel-head">
        <div>
          <h2>Usage by model</h2>
          <p>Successful requests grouped by the final model alias that answered, with tokens and recorded cost.</p>
        </div>
        <span className="panel-tag">{models.length} models</span>
      </div>

      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              {COLUMNS.map((column) => (
                <th key={column.id} className={column.numeric ? "numeric" : ""} aria-sort={ariaSort(column.id)} scope="col">
                  <button type="button" onClick={() => toggleSort(column.id)}>
                    {column.label}
                    <span className="sort-caret" aria-hidden="true">
                      {sort.column === column.id ? (sort.direction === "asc" ? "▲" : "▼") : "⇅"}
                    </span>
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={COLUMNS.length} className="empty-cell">No successful model usage recorded yet.</td>
              </tr>
            ) : (
              rows.map((model) => (
                <tr key={model.model}>
                  <td>
                    <span className="model-name">{model.model}</span>
                    {model.model_identifiers?.length > 0 && (
                      <small className="model-detail">{model.model_identifiers.join(", ")}</small>
                    )}
                  </td>
                  <td className="muted">{model.providers.join(", ") || "—"}</td>
                  <td className="numeric">{numberFormatter.format(model.requests)}</td>
                  <td className="numeric muted">{percentFormatter.format(model.request_percentage)}%</td>
                  <td className="numeric">{numberFormatter.format(model.input_tokens)}</td>
                  <td className="numeric">{numberFormatter.format(model.output_tokens)}</td>
                  <td className="numeric total-cell">{numberFormatter.format(model.total_tokens)}</td>
                  <td className="numeric">{costFormatter.format(model.cost)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </article>
  );
}
