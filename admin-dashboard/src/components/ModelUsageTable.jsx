const numberFormatter = new Intl.NumberFormat("en-US");
const percentFormatter = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const costFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

export default function ModelUsageTable({ models }) {
  return (
    <article className="panel table-panel">
      <div className="panel-heading">
        <div>
          <h2>Overall Model Usage</h2>
          <p>Successful requests grouped by the final LiteLLM model alias.</p>
        </div>
        <span className="row-count">{models.length} models</span>
      </div>

      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Model</th>
              <th>Provider</th>
              <th className="numeric">Requests</th>
              <th className="numeric">Request Share</th>
              <th className="numeric">Input Tokens</th>
              <th className="numeric">Output Tokens</th>
              <th className="numeric">Total Tokens</th>
              <th className="numeric">Cost</th>
            </tr>
          </thead>
          <tbody>
            {models.length === 0 ? (
              <tr><td colSpan="8" className="empty-cell">No successful model usage recorded yet.</td></tr>
            ) : models.map((model) => (
              <tr key={model.model}>
                <td>
                  <span className="model-name">{model.model}</span>
                  {model.model_identifiers.length > 0 && (
                    <small className="model-detail">{model.model_identifiers.join(", ")}</small>
                  )}
                </td>
                <td>{model.providers.join(", ") || "—"}</td>
                <td className="numeric">{numberFormatter.format(model.requests)}</td>
                <td className="numeric">{percentFormatter.format(model.request_percentage)}%</td>
                <td className="numeric">{numberFormatter.format(model.input_tokens)}</td>
                <td className="numeric">{numberFormatter.format(model.output_tokens)}</td>
                <td className="numeric total-cell">{numberFormatter.format(model.total_tokens)}</td>
                <td className="numeric">{costFormatter.format(model.cost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </article>
  );
}

