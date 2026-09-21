import { useCallback, useEffect, useMemo, useState } from "react";

import CollaborationSection from "./components/CollaborationSection";
import CostsSection from "./components/CostsSection";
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
import { buildEmployeeRows, loadConsoleData, loadLanAccess, updateLanAccess } from "./dataSources";
import { summariseProviders } from "./modelUsage";

const openWebUIUrl = import.meta.env.VITE_OPENWEBUI_URL || "/";

const integerFormatter = new Intl.NumberFormat("en-US");
const costFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 6,
});

/* Icons: the same 24×24 outline set as the employee platform. */
const ICONS = {
  overview: "M3.75 5.25h6v6h-6zm10.5 0h6v3.75h-6zm0 7.5h6v6h-6zm-10.5 2.25h6v3.75h-6z",
  employees:
    "M15 7.5a3 3 0 1 1-6 0 3 3 0 0 1 6 0zm4.5 12v-.75a4.5 4.5 0 0 0-4.5-4.5h-6a4.5 4.5 0 0 0-4.5 4.5v.75",
  costs:
    "M12 6v12m-3-2.818.879.659c1.171.879 3.07.879 4.242 0 1.172-.879 1.172-2.303 0-3.182C13.536 12.219 12.768 12 12 12c-.725 0-1.45-.22-2.003-.659-1.106-.879-1.106-2.303 0-3.182s2.9-.879 4.006 0l.415.33M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z",
  models:
    "M6 18.75a2.25 2.25 0 1 0 0-4.5 2.25 2.25 0 0 0 0 4.5zm12-9a2.25 2.25 0 1 0 0-4.5 2.25 2.25 0 0 0 0 4.5zM8.25 16.5h6a3 3 0 0 0 0-6h-4.5a3 3 0 0 1 0-6h6",
  collaboration:
    "M15 7.5a3 3 0 1 1-6 0 3 3 0 0 1 6 0zm5.25 2.25a2.25 2.25 0 1 1-4.5 0 2.25 2.25 0 0 1 4.5 0zm-12 0a2.25 2.25 0 1 1-4.5 0 2.25 2.25 0 0 1 4.5 0zM6.75 19.5v-.75a5.25 5.25 0 0 1 10.5 0v.75m-13.5 0v-.75a3 3 0 0 1 3-3m14.25 3.75v-.75a3 3 0 0 0-3-3",
  system:
    "M12 3.75l7.5 3v5.25c0 4.5-3.2 7.55-7.5 8.25-4.3-.7-7.5-3.75-7.5-8.25V6.75zM9.75 12l1.5 1.5 3-3",
  refresh:
    "M4.5 12a7.5 7.5 0 0 1 12.8-5.3L19.5 9m0-4.5V9H15M19.5 12a7.5 7.5 0 0 1-12.8 5.3L4.5 15m0 4.5V15H9",
  external:
    "M13.5 4.5h6v6m0-6-9 9M18 13.5v4.5a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 6 18V9a1.5 1.5 0 0 1 1.5-1.5H12",
  menu: "M3.75 6.75h16.5M3.75 12h16.5M3.75 17.25h16.5",
  sun: "M12 16.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9zM12 2.25v2.25m0 15v2.25M2.25 12H4.5m15 0h2.25M5.1 5.1l1.6 1.6m10.6 10.6 1.6 1.6M5.1 18.9l1.6-1.6m10.6-10.6 1.6-1.6",
  moon: "M20.25 14.25A8.25 8.25 0 0 1 9.75 3.75a8.25 8.25 0 1 0 10.5 10.5z",
};

function Icon({ name, size = 16 }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={ICONS[name]} />
    </svg>
  );
}

const SECTIONS = [
  { id: "overview", label: "Overview", icon: "overview", blurb: "The state of the AI platform at a glance." },
  { id: "employees", label: "Employees", icon: "employees", blurb: "Who is using CTC ARCH AI and how much." },
  { id: "costs", label: "AI Costs & Limits", icon: "costs", blurb: "Monthly spend, company and employee budgets, blocked requests and audit." },
  { id: "models", label: "Models & providers", icon: "models", blurb: "Which models answered, where they ran, and what it cost." },
  { id: "collaboration", label: "Collaboration", icon: "collaboration", blurb: "Shared projects, shared chats and shared AI use." },
  { id: "system", label: "System", icon: "system", blurb: "What this console can observe about the platform." },
];

function readTheme() {
  try {
    const stored = localStorage.getItem("ctc-console-theme");
    if (stored === "dark" || stored === "light") return stored;
  } catch {
    /* ignore */
  }
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function LoadingSkeleton() {
  return (
    <>
      <div className="stat-grid" aria-busy="true">
        {Array.from({ length: 6 }).map((_, index) => (
          <div className="stat" key={index}>
            <div className="skeleton" style={{ height: 10, width: "58%" }} />
            <div className="skeleton" style={{ height: 24, width: "42%", marginTop: 14 }} />
            <div className="skeleton" style={{ height: 10, width: "70%", marginTop: 10 }} />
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
  const [section, setSection] = useState(() => {
    const hash = window.location.hash.replace("#", "");
    return SECTIONS.some((item) => item.id === hash) ? hash : "overview";
  });
  const [navOpen, setNavOpen] = useState(false);
  const [theme, setTheme] = useState(readTheme);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("ctc-console-theme", theme);
    } catch {
      /* ignore */
    }
  }, [theme]);

  useEffect(() => {
    window.history.replaceState(null, "", `#${section}`);
    setNavOpen(false);
  }, [section]);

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

  useEffect(() => {
    if (!data?.access?.is_superadmin) return undefined;
    const refreshLan = async () => {
      try {
        const lan = await loadLanAccess();
        setData((currentData) => currentData ? ({ ...currentData, lan }) : currentData);
      } catch {
        setData((currentData) => currentData?.lan ? ({
          ...currentData,
          lan: { ...currentData.lan, controller_available: false, display_status: "error", last_error: "LAN controller status is unavailable." },
        }) : currentData);
      }
    };
    const timer = window.setInterval(refreshLan, 3000);
    return () => window.clearInterval(timer);
  }, [data?.access?.is_superadmin]);

  const changeLanAccess = useCallback(async (enabled) => {
    const lan = await updateLanAccess(enabled);
    setData((currentData) => ({ ...currentData, lan }));
    return lan;
  }, []);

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
        .sort((a, b) => b.requests - a.requests)
        .map((user) => ({
          name: user.name || user.email || "Unnamed user",
          requests: user.requests,
          totalTokens: user.total_tokens,
        })),
    [employeeRows],
  );

  const modelChartData = useMemo(
    () =>
      [...(data?.modelUsage.models ?? [])]
        .sort((a, b) => b.requests - a.requests)
        .map((model) => ({
          name: model.model,
          requests: model.requests,
          totalTokens: model.total_tokens,
        })),
    [data],
  );

  const collaborationTotals = data?.collaboration?.totals ?? null;
  const videoTotals = useMemo(() => (data?.videoUsage ?? []).reduce(
    (totals, row) => ({
      jobs: totals.jobs + (row.jobs ?? 0),
      completed: totals.completed + (row.status === "completed" ? (row.jobs ?? 0) : 0),
      cost: totals.cost + (row.provider_cost_usd ?? 0),
    }),
    { jobs: 0, completed: 0, cost: 0 },
  ), [data]);
  const current = SECTIONS.find((item) => item.id === section) ?? SECTIONS[0];
  const dark = theme === "dark";

  return (
    <div className="console">
      {navOpen ? <div className="console-scrim" role="presentation" onClick={() => setNavOpen(false)} /> : null}

      <aside className="console-rail" data-open={navOpen} aria-label="Console navigation">
        <a className="console-brand" href={openWebUIUrl || "#"} aria-label="Open CTC ARCH AI">
          <span className="console-brand-mark">CTC</span>
          <span>
            <strong>CTC ARCH AI</strong>
            <small>Insights</small>
          </span>
        </a>

        <nav className="console-nav" aria-label="Sections">
          <div className="console-nav-label">Operations</div>
          {SECTIONS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="console-nav-item"
              aria-current={section === item.id ? "page" : undefined}
              onClick={() => setSection(item.id)}
            >
              <Icon name={item.icon} size={16} />
              {item.label}
            </button>
          ))}
        </nav>

        <div className="console-rail-foot">
          <a href={openWebUIUrl || "/"}>
            <Icon name="external" size={13} />
            Back to CTC ARCH AI
          </a>
          <div>Every figure comes from a backend response. Nothing is estimated.</div>
        </div>
      </aside>

      <div className="console-body">
        <header className="console-header">
          <div className="console-header-lead">
            <button type="button" className="icon-btn" style={{ display: "none" }} aria-hidden="true" tabIndex={-1} />
            <button
              type="button"
              className="icon-btn console-menu-btn"
              aria-label="Open navigation"
              onClick={() => setNavOpen(true)}
            >
              <Icon name="menu" size={16} />
            </button>
            <div style={{ minWidth: 0 }}>
              <div className="console-eyebrow">Administrator console</div>
              <div className="console-title">{current.label}</div>
            </div>
          </div>

          <div className="console-header-actions">
            {lastUpdated && status === "ready" ? (
              <span className="freshness">
                Updated {lastUpdated.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              </span>
            ) : null}
            <button
              type="button"
              className="icon-btn"
              aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
              title={dark ? "Light mode" : "Dark mode"}
              onClick={() => setTheme(dark ? "light" : "dark")}
            >
              <Icon name={dark ? "sun" : "moon"} size={16} />
            </button>
            <button type="button" className="btn btn-secondary" onClick={load} disabled={status === "loading"}>
              <Icon name="refresh" size={14} />
              {status === "loading" ? "Refreshing…" : "Refresh"}
            </button>
          </div>
        </header>

        <main className="console-main">
          {status === "loading" && !data ? <LoadingSkeleton /> : null}

          {status === "error" ? (
            <section className={`state-panel state-panel--${errorKind}`} role="alert">
              <span className="state-icon">
                {errorKind === "forbidden" ? "403" : errorKind === "unauthenticated" ? "401" : "!"}
              </span>
              <h2>
                {errorKind === "forbidden"
                  ? "Administrator access required"
                  : errorKind === "unauthenticated"
                    ? "Sign-in required"
                    : "Console unavailable"}
              </h2>
              <p>{message}</p>
              <div className="state-actions">
                {errorKind === "unauthenticated" && openWebUIUrl ? (
                  <a className="btn btn-primary" href={openWebUIUrl}>
                    Open CTC ARCH AI
                  </a>
                ) : null}
                <button type="button" className="btn btn-secondary" onClick={load}>
                  Try again
                </button>
              </div>
            </section>
          ) : null}

          {status === "ready" && data ? (
            <>
              <div className="console-page-head">
                <div>
                  <h1>{current.label}</h1>
                  <p>{current.blurb}</p>
                </div>
              </div>

              {section === "overview" ? (
                <>
                  <div className="stat-grid">
                    <StatTile
                      label="AI requests"
                      value={integerFormatter.format(totals.requests)}
                      accent="blue"
                      note="Successful gateway requests, all time"
                    />
                    <StatTile
                      label="Billed spend"
                      value={costFormatter.format(totals.cost)}
                      accent="gold"
                      note={providers?.hasExternal ? "Recorded by LiteLLM across providers" : "Zero — all AI runs on CTC ARCH hardware"}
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
                    <StatTile
                      label="Video jobs"
                      value={integerFormatter.format(videoTotals.jobs)}
                      note={`${integerFormatter.format(videoTotals.completed)} completed · ${costFormatter.format(videoTotals.cost)} provider cost`}
                    />
                  </div>

                  <div className="console-grid console-grid--two">
                    <ProviderPanel providers={providers} />

                    <article className="console-panel">
                      <div className="console-panel-head">
                        <div>
                          <h2>Busiest models</h2>
                          <p>Successful requests by the final model alias that answered, after AI Router selection.</p>
                        </div>
                        <span className="panel-tag">{data.modelUsage.models.length} models</span>
                      </div>
                      <div className="console-panel-body">
                        <MeterList
                          items={[...data.modelUsage.models]
                            .sort((a, b) => b.requests - a.requests)
                            .map((model) => ({
                              key: model.model,
                              name: model.model,
                              value: model.requests,
                              meta: `${integerFormatter.format(model.total_tokens)} tokens · ${model.providers.join(", ") || "provider not recorded"}`,
                            }))}
                          emptyTitle="No model usage yet"
                          emptyText="Model activity appears once employees start using CTC ARCH AI."
                        />
                      </div>
                    </article>
                  </div>

                  <div className="notice notice--info">
                    <span>
                      Monthly spend trends, company and employee budgets, blocked requests and the budget audit log are in{" "}
                      <button type="button" className="link-btn" onClick={() => setSection("costs")}>
                        AI Costs &amp; Limits
                      </button>
                      . Budgets are enforced by the AI Router before every paid call. The figures above are lifetime totals.
                    </span>
                  </div>
                </>
              ) : null}

              {section === "employees" ? (
                <>
                  <div className="stat-grid">
                    <StatTile label="Employees" value={integerFormatter.format(totals.users)} note="Open WebUI accounts" />
                    <StatTile
                      label="With usage"
                      value={integerFormatter.format(totals.activeUsers)}
                      accent="blue"
                      note="At least one successful request"
                    />
                    <StatTile
                      label="Requests per active employee"
                      value={totals.activeUsers ? integerFormatter.format(Math.round(totals.requests / totals.activeUsers)) : "—"}
                      note="Average across employees with usage"
                    />
                  </div>

                  <div className="console-grid">
                    <EmployeeTable rows={employeeRows} />
                  </div>

                  <div className="console-grid console-grid--two">
                    <UsageChart
                      title="Requests per employee"
                      subtitle="Employees with at least one successful request, busiest first"
                      data={chartData}
                      dataKey="requests"
                      seriesName="Requests"
                    />
                    <UsageChart
                      title="Tokens per employee"
                      subtitle="Input and output tokens recorded by LiteLLM"
                      data={chartData}
                      dataKey="totalTokens"
                      seriesName="Tokens"
                      color="var(--chart-2)"
                    />
                  </div>

                  <Unavailable
                    title="Last activity per employee"
                    reason="The usage aggregate does not include a timestamp, so the console cannot show when an employee last used AI without inventing a value."
                    requires="Returning a max(startTime) per user from the spend log query."
                  />
                </>
              ) : null}

              {section === "models" ? (
                <>
                  <div className="console-grid console-grid--two">
                    <ProviderPanel providers={providers} />
                    <UsageChart
                      title="Requests by model"
                      subtitle="Successful requests by final model alias, busiest first"
                      data={modelChartData}
                      dataKey="requests"
                      seriesName="Requests"
                    />
                  </div>

                  <div className="console-grid">
                    <ModelUsageTable models={data.modelUsage.models} />
                  </div>

                  <div className="console-grid">
                    <EmployeeModelChart users={data.modelUsage.users} models={data.modelUsage.models} dark={dark} />
                  </div>

                  <div className="console-grid">
                    <UserModelUsageTable users={data.modelUsage.users} models={data.modelUsage.models} />
                  </div>

                  <div className="notice notice--info">
                    <span>
                      Employees select a single <strong>CTC ARCH AI</strong> entry point. The AI Router chooses the
                      model behind it; the aliases above are what actually answered, including any fallback.
                    </span>
                  </div>
                </>
              ) : null}

              {section === "costs" ? <CostsSection refreshToken={lastUpdated?.getTime()} /> : null}

              {section === "collaboration" ? (
                <CollaborationSection collaboration={data.collaboration} error={data.collaborationError} />
              ) : null}

              {section === "system" ? (
                <SystemSection
                  dependencies={data.dependencies}
                  lastUpdated={lastUpdated}
                  access={data.access}
                  lan={data.lan}
                  onLanChange={changeLanAccess}
                />
              ) : null}

              <footer className="console-foot">
                <span>CTC ARCH AI · Administrator console</span>
                <span>Sources: Open WebUI accounts · LiteLLM spend logs · collaboration analytics</span>
              </footer>
            </>
          ) : null}
        </main>
      </div>
    </div>
  );
}
