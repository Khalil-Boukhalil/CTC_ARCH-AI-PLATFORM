const numberFormatter = new Intl.NumberFormat("en-US");
const costFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 6,
});

export default function UsageTable({ users }) {
  return (
    <article className="panel table-panel">
      <div className="panel-heading">
        <div>
          <h2>Employee AI Usage</h2>
          <p>Current Open WebUI users joined to their LiteLLM usage totals.</p>
        </div>
        <span className="row-count">{users.length} users</span>
      </div>

      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Email</th>
              <th>Role</th>
              <th className="numeric">Requests</th>
              <th className="numeric">Input Tokens</th>
              <th className="numeric">Output Tokens</th>
              <th className="numeric">Total Tokens</th>
              <th className="numeric">Cost</th>
            </tr>
          </thead>
          <tbody>
            {users.map((user) => (
              <tr key={user.user_id}>
                <td className="name-cell">{user.name || "—"}</td>
                <td>{user.email || "—"}</td>
                <td>
                  <span className={`role-badge role-badge--${user.role}`}>
                    {user.role || "unknown"}
                  </span>
                </td>
                <td className="numeric">{numberFormatter.format(user.requests)}</td>
                <td className="numeric">{numberFormatter.format(user.input_tokens)}</td>
                <td className="numeric">{numberFormatter.format(user.output_tokens)}</td>
                <td className="numeric total-cell">{numberFormatter.format(user.total_tokens)}</td>
                <td className="numeric">{costFormatter.format(user.cost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </article>
  );
}
