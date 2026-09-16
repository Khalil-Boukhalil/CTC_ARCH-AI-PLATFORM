import { modelNames, requestsForModel } from "../modelUsage";

const numberFormatter = new Intl.NumberFormat("en-US");
const costFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 6,
});

/** Full employee × model matrix. Wide by nature, so it scrolls horizontally. */
export default function UserModelUsageTable({ users, models }) {
  const names = modelNames(models);

  return (
    <article className="console-panel">
      <div className="console-panel-head">
        <div>
          <h2>Requests per employee and model</h2>
          <p>Every employee against every model alias that has answered a request. Scroll horizontally for the full matrix.</p>
        </div>
        <span className="panel-tag">{users.length} employees · {names.length} models</span>
      </div>

      <div className="table-scroll">
        <table style={{ minWidth: `${720 + names.length * 128}px` }}>
          <thead>
            <tr>
              <th scope="col">Employee</th>
              <th scope="col" className="numeric">Requests</th>
              {names.map((name) => (
                <th key={name} scope="col" className="numeric" title={name}>
                  <span className="model-name" style={{ textTransform: "none", letterSpacing: 0 }}>{name}</span>
                </th>
              ))}
              <th scope="col">Most used</th>
              <th scope="col" className="numeric">Total tokens</th>
              <th scope="col" className="numeric">Cost</th>
            </tr>
          </thead>
          <tbody>
            {users.length === 0 ? (
              <tr>
                <td colSpan={5 + names.length} className="empty-cell">No employees found.</td>
              </tr>
            ) : (
              users.map((user) => (
                <tr key={user.user_id}>
                  <td>
                    <div className="identity-text">
                      <span className="identity-name">{user.name || "—"}</span>
                      <span className="identity-email">{user.email || ""}</span>
                    </div>
                  </td>
                  <td className="numeric">{numberFormatter.format(user.requests)}</td>
                  {names.map((name) => {
                    const value = requestsForModel(user, name);
                    return (
                      <td key={name} className={`numeric${value === 0 ? " muted" : ""}`}>
                        {value === 0 ? "·" : numberFormatter.format(value)}
                      </td>
                    );
                  })}
                  <td>{user.most_used_model ? <span className="model-badge">{user.most_used_model}</span> : "—"}</td>
                  <td className="numeric total-cell">{numberFormatter.format(user.total_tokens)}</td>
                  <td className="numeric">{costFormatter.format(user.cost)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </article>
  );
}
