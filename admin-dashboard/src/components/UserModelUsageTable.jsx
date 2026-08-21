import { modelNames, requestsForModel } from "../modelUsage";

const numberFormatter = new Intl.NumberFormat("en-US");
const costFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

export default function UserModelUsageTable({ users, models }) {
  const names = modelNames(models);

  return (
    <article className="panel table-panel">
      <div className="panel-heading">
        <div>
          <h2>Model Usage by Employee</h2>
          <p>Current Open WebUI employees joined to successful final-model usage.</p>
        </div>
        <span className="row-count">{users.length} users</span>
      </div>

      <div className="table-scroll">
        <table style={{ minWidth: `${900 + names.length * 135}px` }}>
          <thead>
            <tr>
              <th>Name</th>
              <th>Email</th>
              <th className="numeric">Requests</th>
              {names.map((name) => <th key={name} className="numeric">{name}</th>)}
              <th>Most Used Model</th>
              <th className="numeric">Total Tokens</th>
              <th className="numeric">Cost</th>
            </tr>
          </thead>
          <tbody>
            {users.map((user) => (
              <tr key={user.user_id}>
                <td className="name-cell">{user.name || "—"}</td>
                <td>{user.email || "—"}</td>
                <td className="numeric">{numberFormatter.format(user.requests)}</td>
                {names.map((name) => (
                  <td key={name} className="numeric">
                    {numberFormatter.format(requestsForModel(user, name))}
                  </td>
                ))}
                <td>
                  {user.most_used_model
                    ? <span className="model-badge">{user.most_used_model}</span>
                    : "—"}
                </td>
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

