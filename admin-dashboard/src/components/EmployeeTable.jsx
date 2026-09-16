import { useMemo, useState } from "react";

const numberFormatter = new Intl.NumberFormat("en-US");
const costFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 6,
});

const COLUMNS = [
  { id: "name", label: "Employee", numeric: false },
  { id: "role", label: "Role", numeric: false },
  { id: "mostUsedModel", label: "Most used model", numeric: false },
  { id: "requests", label: "Requests", numeric: true },
  { id: "input_tokens", label: "Input tokens", numeric: true },
  { id: "output_tokens", label: "Output tokens", numeric: true },
  { id: "total_tokens", label: "Total tokens", numeric: true },
  { id: "cost", label: "Cost", numeric: true },
];

function initials(value) {
  const parts = String(value || "").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  return (parts[0][0] + (parts[1]?.[0] ?? "")).toUpperCase();
}

/**
 * Employee usage, joined from /admin/usage and /admin/model-usage.
 *
 * Search, sort and the activity filter are all client-side over data already
 * fetched, so they add no API surface and cannot leak anything the backend did
 * not already authorise for this administrator.
 */
export default function EmployeeTable({ rows }) {
  const [query, setQuery] = useState("");
  const [onlyActive, setOnlyActive] = useState(false);
  const [sort, setSort] = useState({ column: "requests", direction: "desc" });

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const filtered = rows.filter((row) => {
      if (onlyActive && row.requests <= 0) return false;
      if (!needle) return true;
      return [row.name, row.email, row.role, row.mostUsedModel]
        .filter(Boolean)
        .some((field) => String(field).toLowerCase().includes(needle));
    });

    const { column, direction } = sort;
    const factor = direction === "asc" ? 1 : -1;
    return [...filtered].sort((a, b) => {
      const left = column === "name" ? a.name || a.email || "" : a[column];
      const right = column === "name" ? b.name || b.email || "" : b[column];
      if (typeof left === "number" && typeof right === "number") {
        return (left - right) * factor;
      }
      return String(left ?? "").localeCompare(String(right ?? ""), undefined, {
        sensitivity: "base",
      }) * factor;
    });
  }, [rows, query, onlyActive, sort]);

  const toggleSort = (column) => {
    setSort((current) =>
      current.column === column
        ? { column, direction: current.direction === "asc" ? "desc" : "asc" }
        : { column, direction: COLUMNS.find((c) => c.id === column)?.numeric ? "desc" : "asc" },
    );
  };

  const ariaSort = (column) =>
    sort.column === column ? (sort.direction === "asc" ? "ascending" : "descending") : "none";

  return (
    <article className="console-panel">
      <div className="console-panel-head">
        <div>
          <h2>Employee AI usage</h2>
          <p>
            Current Open WebUI employees joined to their successful LiteLLM usage. Employees with
            no recorded requests appear with zero totals.
          </p>
        </div>
        <span className="panel-tag">
          {visible.length} of {rows.length}
        </span>
      </div>

      <div className="toolbar">
        <input
          className="toolbar-search"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search by name, email, role or model"
          aria-label="Search employees"
        />
        <div className="toolbar-filters">
          <button
            type="button"
            className="filter-chip"
            aria-pressed={onlyActive}
            onClick={() => setOnlyActive((value) => !value)}
          >
            Only employees with usage
          </button>
        </div>
      </div>

      <div className="console-panel-body" style={{ padding: 0 }}>
        {visible.length === 0 ? (
          <div className="console-empty">
            <span className="console-empty-title">No matching employees</span>
            <span className="console-empty-text">
              Adjust the search term or clear the usage filter to see the full directory.
            </span>
          </div>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  {COLUMNS.map((column) => (
                    <th
                      key={column.id}
                      className={`sortable${column.numeric ? " numeric" : ""}`}
                      aria-sort={ariaSort(column.id)}
                      scope="col"
                    >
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
                {visible.map((row) => (
                  <tr key={row.user_id}>
                    <td>
                      <div className="identity">
                        <span className="identity-avatar" aria-hidden="true">
                          {initials(row.name || row.email)}
                        </span>
                        <span className="identity-text">
                          <span className="identity-name">{row.name || "Unnamed user"}</span>
                          <span className="identity-email">{row.email}</span>
                        </span>
                      </div>
                    </td>
                    <td>
                      <span className="role-pill" data-role={row.role}>
                        {row.role}
                      </span>
                    </td>
                    <td>{row.mostUsedModel || "—"}</td>
                    <td className="numeric">{numberFormatter.format(row.requests)}</td>
                    <td className="numeric">{numberFormatter.format(row.input_tokens)}</td>
                    <td className="numeric">{numberFormatter.format(row.output_tokens)}</td>
                    <td className="numeric">{numberFormatter.format(row.total_tokens)}</td>
                    <td className="numeric">{costFormatter.format(row.cost)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </article>
  );
}
