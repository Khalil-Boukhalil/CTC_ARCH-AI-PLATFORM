import { useCallback, useEffect, useMemo, useState } from "react";

import CollaborationSection from "./components/CollaborationSection";
import EmployeeModelChart from "./components/EmployeeModelChart";
import EmployeeTable from "./components/EmployeeTable";
import MeterList from "./components/MeterList";
import ModelUsageTable from "./components/ModelUsageTable";
import ProviderPanel from "./components/ProviderPanel";
import StatTile from "./components/StatTile";
import SystemSection from "./components/SystemSection";
import Unavailable from "./components/Unavailable";
import UsageChart from "./components/UsageChart";
import UserModelUsageTable from "./components/UserModelUsageTable";
import { buildEmployeeRows, loadConsoleData } from "./dataSources";
import { modelColor, summariseProviders } from "./modelUsage";

const openWebUIUrl = import.meta.env.VITE_OPENWEBUI_URL || "/";

const integerFormatter = new Intl.NumberFormat("en-US");
const costFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 6,
});

const SECTIONS = [
  { id: "overview", label: "Overview" },
  { id: "employees", label: "Employees" },
  { id: "models", label: "Models & providers" },
  { id: "collaboration", label: "Collaboration" },
  { id: "system", label: "System" },
];

function LoadingSkeleton() {
  return (
    <>
      <div className="stat-grid">
        {Array.from({ length: 6 }).map((_, index) => (
          <div className="stat" key={index}>
            <div className="skeleton" style={{ height: 10, width: "58%" }} />
            <div className="skeleton" style={{ height: 26, width: "42%", marginTop: 14 }} />
          </div>
        ))}
      </div>
      <div className="console-grid console-grid--two">
        {[0, 1].map((index) => (
          <div className="console-panel" key={index}>
            <div className="console-panel-head">
              <div style={{ width: "100%" }}>
                <div className="skeleton" style={{ height: 13, width: "34%" }} />
                <div className="skeleton" style={{ height: 10, width: "70%", marginTop: 10 }} />
              </div>
            </div>
            <div className="console-panel-body">
              <div className="skeleton" style={{ height: 190, width: "100%" }} />
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

export default function App() {
  const [data, setData] = useState(null);
  const [status, setStatus] = useState("loading");
  const [message, setMessage] = useState("");
  const [errorKind, setErrorKind] = useState(null);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [section, setSection] = useState("overview");

  const load = useCallback(async () => {
    setStatus("loading");
    setMessage("");
    setErrorKind(null);
    try {
      const result = await loadConsoleData();
      setData(result);
      setLastUpdated(new Date());
      setStatus("ready");
    } catch (error) {
      setData(null);
      setErrorKind(error.kind ?? "error");
      setStatus("error");
      setMessage(error.message || "Unable to reach the Admin API.");
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const employeeRows = useMemo(
    () => (data ? buildEmployeeRows(data.users, data.modelUsage.users) : []),
    [data],
  );

  const providers = useMemo(
    () => (data ? summariseProviders(data.modelUsage.providers ?? []) : null),
    [data],
  );

  const totals = useMemo(() => {
    if (!data) return null;
    const gateway = data.modelUsage.totals;
    return {
      users: data.users.length,
      activeUsers: data.users.filter((user) => user.requests > 0).length,
      requests: gateway.requests,
      inputTokens: gateway.input_tokens,
      outputTokens: gateway.output_tokens,
      totalTokens: gateway.total_tokens,
      cost: gateway.cost,
    };
  }, [data]);

  const chartData = useMemo(
    () =>
      employeeRows
        .filter((user) => user.requests > 0)
        .map((user) => ({
          name: user.name || user.email || "Unnamed user",
          requests: user.requests,
          totalTokens: user.total_tokens,
        })),
    [employeeRows],
  );

  const modelChartData = useMemo(
    () =>
      (data?.modelUsage.models ?? []).map((model) => ({
        name: model.model,
        requests: model.requests,
        totalTokens: model.total_tokens,
      })),
    [data],
  );

  const modelColors = useMemo(
    () => (data?.modelUsage.models ?? []).map((_, index) => modelColor(index)),
    [data],
  );

  const collaborationTotals = data?.collaboration?.totals ?? null;

  return (
    <div className="console">
      <header className="topbar">
        <a className="brand" href={openWebUIUrl || "#"} aria-label="Open CTC-ARCH AI">
          <span className="brand-mark">CTC</span>
          <span>
            <strong>CTC-ARCH AI</strong>
            <small>Administrator console</small>
          </span>
        </a>
        <div className="topbar-actions">
          {lastUpdated && status === "ready" && (
            <span className="freshness">
              Updated{" "}
              {lastUpdated.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
            </span>
          )}
          <button
            type="button"
            className="refresh-button"
            onClick={load}
            disabled={status === "loading"}
          >
            {status === "loading" ? "Loading…" : "Refresh data"}
          </button>
        </div>
      </header>

      <main className="console-main">
        <section className="console-intro">
          <div>
            <p className="eyebrow">AI operations</p>
            <h1>Administrator console</h1>
            <p>
              Live Open WebUI accounts, LiteLLM usage and shared-project activity across CTC-ARCH
              AI. Every figure below comes from a backend response — nothing is estimated.
            </p>
          </div>
        </section>

        {status === "loading" && !data && <LoadingSkeleton />}

        {status === "error" && (
          <section className={`state-panel state-panel--${errorKind}`} role="alert">
            <span className="state-icon">
              {errorKind === "forbidden" ? "403" : errorKind === "unauthenticated" ? "401" : "!"}
            </span>
            <h2>
              {errorKind === "forbidden"
                ? "Administrator access required"
                : errorKind === "unauthenticated"
                  ? "Open WebUI sign-in required"
                  : "Console unavailable"}
            </h2>
            <p>{message}</p>
            <div className="state-actions">
              {errorKind === "unauthenticated" && openWebUIUrl && (
                <a className="primary-link" href={openWebUIUrl}>
                  Open CTC-ARCH AI
                </a>
              )}
              <button type="button" className="secondary-button" onClick={load}>
                Try again
              </button>
            </div>
          </section>
        )}

        {status === "ready" && data && (
          <>
            <nav className="console-nav" role="tablist" aria-label="Console sections">
              {SECTIONS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  className="console-tab"
                  aria-selected={section === item.id}
                  onClick={() => setSection(item.id)}
                >
                  {item.label}
                </button>
              ))}
            </nav>

            {/* ---------------- Overview ---------------- */}
            {section === "overview" && (
              <>
                <div className="stat-grid">
                  <StatTile
                    label="AI requests"
                    value={integerFormatter.format(totals.requests)}
                    accent="blue"
                    note="All successful LiteLLM gateway requests"
                  />
                  <StatTile
                    label="Employees with usage"
                    value={`${integerFormatter.format(totals.activeUsers)} of ${integerFormatter.format(totals.users)}`}
                    note="Accounts that have sent at least one request"
                  />
                  <StatTile
                    label="Total tokens"
                    value={integerFormatter.format(totals.totalTokens)}
                    note={`${integerFormatter.format(totals.inputTokens)} in · ${integerFormatter.format(totals.outputTokens)} out`}
                  />
                  <StatTile
                    label="Billed spend"
                    value={costFormatter.format(totals.cost)}
                    accent="gold"
                    note={
                      providers?.hasExternal
                        ? "Recorded by LiteLLM across all providers"
                        : "Zero — all AI runs on CTC-ARCH hardware"
                    }
                  />
                  <StatTile
                    label="Models in use"
                    value={integerFormatter.format(data.modelUsage.models.length)}
                    note="Distinct final model aliases"
                  />
                  {collaborationTotals ? (
                    <StatTile
                      label="Active shared projects"
                      value={integerFormatter.format(collaborationTotals.active_projects ?? 0)}
                      note={`${integerFormatter.format(collaborationTotals.shared_chats ?? 0)} shared chats`}
                    />
                  ) : (
                    <StatTile label="Active shared projects" value="" unavailable />
                  )}
                </div>

                <div className="console-grid console-grid--two">
                  <ProviderPanel providers={providers} />

                  <article className="console-panel">
                    <div className="console-panel-head">
                      <div>
                        <h2>Busiest models</h2>
                        <p>
                          Successful requests by the final model alias that answered, after AI
                          Router selection.
                        </p>
                      </div>
                      <span className="panel-tag">{data.modelUsage.models.length} models</span>
                    </div>
                    <div className="console-panel-body">
                      <MeterList
                        items={data.modelUsage.models.map((model) => ({
                          key: model.model,
                          name: model.model,
                          value: model.requests,
                          meta: `${integerFormatter.format(model.total_tokens)} tokens · ${
                            model.providers.join(", ") || "provider not recorded"
                          }`,
                        }))}
                        emptyTitle="No model usage yet"
                        emptyText="Model activity appears once employees start using CTC-ARCH AI."
                      />
                    </div>
                  </article>
                </div>

                <div className="console-grid console-grid--two">
                  <Unavailable
                    title="Usage trends over time"
                    reason="The usage endpoints return lifetime totals only. No timestamp is included in the aggregates, so daily, weekly or month-to-date trends cannot be charted."
                    requires="A time-bucketed aggregate over the LiteLLM spend logs."
                  />
                  <Unavailable
                    title="Budgets and quotas"
                    reason="Per-employee and per-team spending limits are not implemented in the backend, so no quota controls are shown. Displaying them would imply enforcement that does not exist."
                    requires="Quota storage plus enforcement in the AI Router before any UI is added."
                  />
                </div>
              </>
            )}

            {/* ---------------- Employees ---------------- */}
            {section === "employees" && (
              <>
                <EmployeeTable rows={employeeRows} />

                <div className="console-grid console-grid--two" style={{ marginTop: 18 }}>
                  <UsageChart
                    title="Requests per employee"
                    subtitle="Employees with at least one successful request"
                    data={chartData}
                    dataKey="requests"
                    color="#1f5f8b"
                  />
                  <UsageChart
                    title="Token usage per employee"
                    subtitle="Input and output tokens recorded by LiteLLM"
                    data={chartData}
                    dataKey="totalTokens"
                    color="#c8962e"
                  />
                </div>

                <Unavailable
                  title="Last activity per employee"
                  reason="The usage aggregate does not include a timestamp, so the console cannot show when an employee last used AI without inventing a value."
                  requires="Returning a max(startTime) per user from the spend log query."
                />
              </>
            )}

            {/* ---------------- Models & providers ---------------- */}
            {section === "models" && (
              <>
                <div className="console-grid console-grid--two">
                  <ProviderPanel providers={providers} />
                  <UsageChart
                    title="Requests by model"
                    subtitle="Successful requests by final LiteLLM model alias"
                    data={modelChartData}
                    dataKey="requests"
                    color="#1f5f8b"
                    colors={modelColors}
                  />
                </div>

                <div className="console-grid">
                  <ModelUsageTable models={data.modelUsage.models} />
                </div>

                <div className="console-grid">
                  <EmployeeModelChart users={data.modelUsage.users} models={data.modelUsage.models} />
                </div>

                <div className="console-grid">
                  <UserModelUsageTable
                    users={data.modelUsage.users}
                    models={data.modelUsage.models}
                  />
                </div>

                <div className="notice notice--muted">
                  <span>
                    Employees select a single <strong>CTC-ARCH AI</strong> entry point. The AI Router
                    chooses the model behind it, and the aliases above are what actually answered.
                  </span>
                </div>
              </>
            )}

            {/* ---------------- Collaboration ---------------- */}
            {section === "collaboration" && (
              <CollaborationSection
                collaboration={data.collaboration}
                error={data.collaborationError}
              />
            )}

            {/* ---------------- System ---------------- */}
            {section === "system" && (
              <SystemSection dependencies={data.dependencies} lastUpdated={lastUpdated} />
            )}
          </>
        )}
      </main>

      <footer>
        <span>CTC-ARCH AI</span>
        <span>Usage data: Open WebUI + LiteLLM + collaboration analytics</span>
      </footer>
    </div>
  );
}
