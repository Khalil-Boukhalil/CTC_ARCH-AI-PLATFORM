import { useCallback, useEffect, useMemo, useState } from "react";

import KpiCard from "./components/KpiCard";
import EmployeeModelChart from "./components/EmployeeModelChart";
import ModelUsageTable from "./components/ModelUsageTable";
import UsageChart from "./components/UsageChart";
import UsageTable from "./components/UsageTable";
import UserModelUsageTable from "./components/UserModelUsageTable";
import { modelColor } from "./modelUsage";

const adminApiUrl = import.meta.env.VITE_ADMIN_API_URL || "/admin-api";
const openWebUIUrl = import.meta.env.VITE_OPENWEBUI_URL || "/";

const integerFormatter = new Intl.NumberFormat("en-US");
const costFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

export default function App() {
  const [users, setUsers] = useState([]);
  const [modelUsage, setModelUsage] = useState({ models: [], users: [], totals: {} });
  const [status, setStatus] = useState("loading");
  const [message, setMessage] = useState("");
  const [lastUpdated, setLastUpdated] = useState(null);

  const loadUsage = useCallback(async () => {
    setStatus("loading");
    setMessage("");

    try {
      const requestOptions = {
        method: "GET",
        credentials: "include",
        headers: { Accept: "application/json" },
      };
      const [response, modelResponse] = await Promise.all([
        fetch(`${adminApiUrl}/admin/usage`, requestOptions),
        fetch(`${adminApiUrl}/admin/model-usage`, requestOptions),
      ]);
      const accessResponse = [response, modelResponse].find(
        (item) => item.status === 401 || item.status === 403,
      );

      if (accessResponse?.status === 401) {
        setUsers([]);
        setModelUsage({ models: [], users: [], totals: {} });
        setStatus("unauthenticated");
        setMessage("Sign in to Open WebUI with an administrator account, then refresh this page.");
        return;
      }

      if (accessResponse?.status === 403) {
        setUsers([]);
        setModelUsage({ models: [], users: [], totals: {} });
        setStatus("forbidden");
        setMessage("Your Open WebUI account does not have administrator access.");
        return;
      }

      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.detail || `Admin API returned HTTP ${response.status}`);
      }
      if (!modelResponse.ok) {
        const error = await modelResponse.json().catch(() => ({}));
        throw new Error(error.detail || `Model analytics API returned HTTP ${modelResponse.status}`);
      }

      const data = await response.json();
      const modelData = await modelResponse.json();
      if (
        !Array.isArray(data)
        || !Array.isArray(modelData.models)
        || !Array.isArray(modelData.users)
      ) {
        throw new Error("Admin API returned an unexpected response.");
      }

      setUsers(data);
      setModelUsage(modelData);
      setLastUpdated(new Date());
      setStatus("ready");
    } catch (error) {
      setUsers([]);
      setModelUsage({ models: [], users: [], totals: {} });
      setStatus("error");
      setMessage(error.message || "Unable to reach the Admin API.");
    }
  }, []);

  useEffect(() => {
    loadUsage();
  }, [loadUsage]);

  const totals = useMemo(
    () =>
      users.reduce(
        (sum, user) => ({
          users: sum.users + 1,
          requests: sum.requests + user.requests,
          inputTokens: sum.inputTokens + user.input_tokens,
          outputTokens: sum.outputTokens + user.output_tokens,
          totalTokens: sum.totalTokens + user.total_tokens,
          cost: sum.cost + user.cost,
        }),
        { users: 0, requests: 0, inputTokens: 0, outputTokens: 0, totalTokens: 0, cost: 0 },
      ),
    [users],
  );

  const chartData = useMemo(
    () =>
      users.map((user) => ({
        name: user.name || user.email || "Unnamed user",
        requests: user.requests,
        totalTokens: user.total_tokens,
      })),
    [users],
  );

  const kpis = [
    { label: "Total Users", value: integerFormatter.format(totals.users), accent: "blue" },
    { label: "Total Requests", value: integerFormatter.format(totals.requests), accent: "navy" },
    { label: "Total Input Tokens", value: integerFormatter.format(totals.inputTokens), accent: "gold" },
    { label: "Total Output Tokens", value: integerFormatter.format(totals.outputTokens), accent: "slate" },
    { label: "Total Tokens", value: integerFormatter.format(totals.totalTokens), accent: "blue" },
    { label: "Total AI Cost", value: costFormatter.format(totals.cost), accent: "gold" },
  ];

  const modelChartData = useMemo(
    () => modelUsage.models.map((model) => ({
      name: model.model,
      requests: model.requests,
      totalTokens: model.total_tokens,
    })),
    [modelUsage.models],
  );

  const modelColors = useMemo(
    () => modelUsage.models.map((_, index) => modelColor(index)),
    [modelUsage.models],
  );

  const accessBlocked = ["unauthenticated", "forbidden", "error"].includes(status);

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href={openWebUIUrl || "#"} aria-label="Open CTC-ARCH AI">
          <span className="brand-mark">CTC</span>
          <span>
            <strong>CTC-ARCH AI</strong>
            <small>Administrator workspace</small>
          </span>
        </a>
        <div className="topbar-actions">
          {lastUpdated && status === "ready" && (
            <span className="freshness">
              Updated {lastUpdated.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
            </span>
          )}
          <button type="button" className="refresh-button" onClick={loadUsage} disabled={status === "loading"}>
            {status === "loading" ? "Loading…" : "Refresh data"}
          </button>
        </div>
      </header>

      <main>
        <section className="page-intro">
          <div>
            <p className="eyebrow">AI operations</p>
            <h1>CTC-ARCH AI — Administrator Workspace</h1>
            <p>Live Open WebUI accounts and LiteLLM usage across CTC-ARCH AI.</p>
          </div>
          <span className="live-badge"><span /> Live data</span>
        </section>

        {status === "loading" && users.length === 0 && (
          <section className="state-panel" aria-live="polite">
            <div className="loading-spinner" />
            <h2>Loading secured usage data</h2>
            <p>Verifying your Open WebUI administrator session.</p>
          </section>
        )}

        {accessBlocked && (
          <section className={`state-panel state-panel--${status}`} role="alert">
            <span className="state-icon">{status === "forbidden" ? "403" : status === "unauthenticated" ? "401" : "!"}</span>
            <h2>{status === "forbidden" ? "Administrator access required" : status === "unauthenticated" ? "Open WebUI sign-in required" : "Dashboard unavailable"}</h2>
            <p>{message}</p>
            <div className="state-actions">
              {status === "unauthenticated" && openWebUIUrl && (
                <a className="primary-link" href={openWebUIUrl}>Open CTC-ARCH AI</a>
              )}
              <button type="button" className="secondary-button" onClick={loadUsage}>Try again</button>
            </div>
          </section>
        )}

        {status === "ready" && (
          <>
            <section className="kpi-grid" aria-label="Usage totals">
              {kpis.map((kpi) => <KpiCard key={kpi.label} {...kpi} />)}
            </section>

            <section className="charts-grid">
              <UsageChart
                title="Requests Per User"
                subtitle="Completed LiteLLM requests by current Open WebUI user"
                data={chartData}
                dataKey="requests"
                color="#1f5f8b"
              />
              <UsageChart
                title="Token Usage Per User"
                subtitle="Total input and output tokens recorded by LiteLLM"
                data={chartData}
                dataKey="totalTokens"
                color="#c8962e"
              />
            </section>

            <UsageTable users={users} />

            <section className="section-heading">
              <p className="eyebrow">Router V1.1</p>
              <h2>Model Usage Analytics</h2>
              <p>Successful LiteLLM requests attributed to the final model that handled each request.</p>
            </section>

            <section className="charts-grid">
              <UsageChart
                title="Requests by Model"
                subtitle="Successful requests by final LiteLLM model alias"
                data={modelChartData}
                dataKey="requests"
                color="#1f5f8b"
                colors={modelColors}
              />
              <UsageChart
                title="Tokens by Model"
                subtitle="Input and output tokens by final LiteLLM model alias"
                data={modelChartData}
                dataKey="totalTokens"
                color="#c8962e"
                colors={modelColors}
              />
            </section>

            <section className="charts-grid charts-grid--single">
              <EmployeeModelChart users={modelUsage.users} models={modelUsage.models} />
            </section>

            <div className="model-tables">
              <ModelUsageTable models={modelUsage.models} />
              <UserModelUsageTable users={modelUsage.users} models={modelUsage.models} />
            </div>
          </>
        )}
      </main>

      <footer>
        <span>CTC-ARCH AI</span>
        <span>Usage data: Open WebUI + LiteLLM</span>
      </footer>
    </div>
  );
}
