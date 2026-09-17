import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import ChartTooltip from "./ChartTooltip";
import MeterList from "./MeterList";
import StatTile from "./StatTile";
import {
  ACTION_LABELS,
  KIND_LABELS,
  REASON_LABELS,
  labelFor,
  limitSourceLabel,
  meterWidth,
  monthOptions,
  parseBudgetInput,
  parseThresholdInput,
  statusLabel,
} from "../costs";
import {
  loadBlockedRequests,
  loadBudgetAudit,
  loadCostOverview,
  loadUserCostDetail,
  resetUserBudget,
  updateBudgetSettings,
  updateGlobalBudget,
  updateUserBudget,
} from "../dataSources";

const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 4 });
const integer = new Intl.NumberFormat("en-US");

function formatMoney(value) {
  return value == null ? "—" : money.format(value);
}

function formatPercent(value) {
  return value == null ? "—" : `${value.toFixed(1)}%`;
}

function formatWhen(value) {
  return new Date(value).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

/** Status is always spelled out; colour only reinforces the text. */
export function BudgetStatus({ status }) {
  return (
    <span className="budget-status" data-status={status}>
      {statusLabel(status)}
    </span>
  );
}

function BudgetMeter({ percent, status, label }) {
  return (
    <span
      className="budget-meter"
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent == null ? undefined : Math.min(100, percent)}
    >
      <span className="budget-meter-fill" data-status={status} style={{ width: meterWidth(percent) }} />
    </span>
  );
}

function DailySpendChart({ daily }) {
  if (!daily.length) {
    return (
      <div className="console-empty">
        <span className="console-empty-title">No paid usage this month</span>
        <span className="console-empty-text">Daily spend appears once LiteLLM records a successful paid call.</span>
      </div>
    );
  }
  const data = daily.map((row) => ({ name: row.date.slice(5), spend: row.spend_usd, requests: row.requests }));
  return (
    <div className="chart-container">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 8 }} barCategoryGap="24%">
          <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
          <XAxis dataKey="name" axisLine={{ stroke: "var(--chart-axis)" }} tickLine={false} tick={{ fill: "var(--chart-tick)", fontSize: 11.5 }} />
          <YAxis axisLine={false} tickLine={false} tick={{ fill: "var(--chart-tick)", fontSize: 11.5 }} tickFormatter={(value) => `$${value}`} width={58} />
          <Tooltip cursor={{ fill: "var(--chart-hover)" }} content={<ChartTooltip formatValue={formatMoney} />} />
          <Bar dataKey="spend" name="Spend (USD)" fill="var(--chart-2)" radius={[4, 4, 0, 0]} maxBarSize={32} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function CompanyBudgetPanel({ overview, editable, onSubmit }) {
  const global = overview.global;
  const settings = overview.settings;
  const [limitText, setLimitText] = useState(global.monthly_limit_usd ?? "");
  const [thresholdText, setThresholdText] = useState(settings.warning_threshold_percent);
  const [defaultText, setDefaultText] = useState(settings.default_user_monthly_limit_usd ?? "");
  const [error, setError] = useState("");

  useEffect(() => {
    setLimitText(global.monthly_limit_usd ?? "");
    setThresholdText(settings.warning_threshold_percent);
    setDefaultText(settings.default_user_monthly_limit_usd ?? "");
  }, [global.monthly_limit_usd, settings.warning_threshold_percent, settings.default_user_monthly_limit_usd]);

  const saveLimit = (event) => {
    event.preventDefault();
    const parsed = parseBudgetInput(limitText);
    if (!parsed.ok) return setError(parsed.error);
    setError("");
    onSubmit(() => updateGlobalBudget({ monthly_limit_usd: parsed.value }), "Company monthly budget saved.");
  };

  const saveSettings = (event) => {
    event.preventDefault();
    const threshold = parseThresholdInput(thresholdText);
    if (!threshold.ok) return setError(threshold.error);
    const fallback = parseBudgetInput(defaultText);
    if (!fallback.ok) return setError(fallback.error);
    setError("");
    onSubmit(
      () => updateBudgetSettings({ warning_threshold_percent: threshold.value, default_user_monthly_limit_usd: fallback.value }),
      "Budget policy saved.",
    );
  };

  const togglePaused = () => {
    const pausing = global.paid_access_enabled;
    if (pausing && !window.confirm("Pause paid AI for every employee? Requests will be blocked until you resume.")) return;
    onSubmit(
      () => updateGlobalBudget({ paid_access_enabled: !pausing }),
      pausing ? "Paid AI paused for everyone." : "Paid AI resumed.",
    );
  };

  return (
    <article className="console-panel">
      <div className="console-panel-head">
        <div>
          <h2>Company budget</h2>
          <p>Applies to every paid AI request, including system traffic, together with each employee's budget.</p>
        </div>
        <BudgetStatus status={global.status} />
      </div>
      <div className="console-panel-body">
        <div className="budget-summary">
          <div>
            <span className="budget-summary-value">{formatMoney(global.used_usd)}</span>
            <span className="budget-summary-label">
              used of {global.monthly_limit_usd == null ? "no limit" : formatMoney(global.monthly_limit_usd)}
            </span>
          </div>
          <div className="budget-summary-side">
            <span>{formatPercent(global.usage_percent)}</span>
            <span className="budget-summary-label">Remaining {formatMoney(global.remaining_usd)}</span>
          </div>
        </div>
        <BudgetMeter percent={global.usage_percent} status={global.status} label="Company budget used" />
        {global.in_flight_usd > 0 ? (
          <p className="field-hint">Includes {formatMoney(global.in_flight_usd)} held for requests still running.</p>
        ) : null}

        {editable ? (
          <>
            <form className="budget-form" onSubmit={saveLimit}>
              <label className="field">
                <span className="field-label">Company monthly budget (USD)</span>
                <input className="field-input" inputMode="decimal" value={limitText} onChange={(event) => setLimitText(event.target.value)} placeholder="No limit" />
              </label>
              <button type="submit" className="btn btn-primary">Save budget</button>
            </form>
            <form className="budget-form" onSubmit={saveSettings}>
              <label className="field">
                <span className="field-label">Warning threshold (%)</span>
                <input className="field-input" inputMode="decimal" value={thresholdText} onChange={(event) => setThresholdText(event.target.value)} />
              </label>
              <label className="field">
                <span className="field-label">Default employee budget (USD)</span>
                <input className="field-input" inputMode="decimal" value={defaultText} onChange={(event) => setDefaultText(event.target.value)} placeholder="No limit" />
              </label>
              <button type="submit" className="btn btn-secondary">Save policy</button>
            </form>
            {error ? <p className="field-error" role="alert">{error}</p> : null}
            <div className="budget-actions">
              <button type="button" className={global.paid_access_enabled ? "btn btn-ghost btn-danger" : "btn btn-primary"} onClick={togglePaused}>
                {global.paid_access_enabled ? "Pause paid AI for everyone" : "Resume paid AI for everyone"}
              </button>
              <span className="field-hint">Empty budget fields mean no limit. A $0 budget blocks all paid requests.</span>
            </div>
          </>
        ) : (
          <p className="field-hint">Budgets can be changed while viewing the current month.</p>
        )}
      </div>
    </article>
  );
}

function EmployeeEditor({ row, month, editable, onSubmit, onClose }) {
  const [limitText, setLimitText] = useState(row.explicit_limit_usd ?? "");
  const [error, setError] = useState("");
  const [detail, setDetail] = useState(null);
  const [detailError, setDetailError] = useState("");

  useEffect(() => {
    let active = true;
    loadUserCostDetail(row.user_id, month)
      .then((result) => active && setDetail(result))
      .catch((failure) => active && setDetailError(failure.message));
    return () => {
      active = false;
    };
  }, [row.user_id, month]);

  const save = (event) => {
    event.preventDefault();
    const parsed = parseBudgetInput(limitText);
    if (!parsed.ok) return setError(parsed.error);
    setError("");
    onSubmit(() => updateUserBudget(row.user_id, { monthly_limit_usd: parsed.value }), `Budget saved for ${row.name || row.email}.`);
  };

  const toggleAccess = () => {
    const disabling = row.paid_access_enabled;
    if (disabling && !window.confirm(`Disable paid AI for ${row.name || row.email}?`)) return;
    onSubmit(
      () => updateUserBudget(row.user_id, { paid_access_enabled: !disabling }),
      disabling ? "Paid AI disabled for this employee." : "Paid AI enabled for this employee.",
    );
  };

  const reset = () => {
    if (!window.confirm("Remove this employee's individual budget and access override?")) return;
    onSubmit(() => resetUserBudget(row.user_id), "Employee now follows the company default.");
  };

  return (
    <div className="employee-editor">
      {editable ? (
      <>
      <form className="budget-form" onSubmit={save}>
        <label className="field">
          <span className="field-label">Individual monthly budget (USD)</span>
          <input className="field-input" inputMode="decimal" value={limitText} onChange={(event) => setLimitText(event.target.value)} placeholder="Company default" autoFocus />
        </label>
        <button type="submit" className="btn btn-primary">Save</button>
        <button type="button" className="btn btn-secondary" onClick={toggleAccess}>
          {row.paid_access_enabled ? "Disable paid AI" : "Enable paid AI"}
        </button>
        <button type="button" className="btn btn-ghost" onClick={reset}>Reset to default</button>
        <button type="button" className="btn btn-ghost" onClick={onClose}>Close</button>
      </form>
      <p className="field-hint">Leave the budget empty to use the company default. The budget applies to the current calendar month.</p>
      {error ? <p className="field-error" role="alert">{error}</p> : null}
      </>
      ) : (
        <button type="button" className="btn btn-ghost" onClick={onClose}>Close</button>
      )}

      <div className="employee-editor-detail">
        <strong>Usage this period</strong>
        {detailError ? <p className="field-error">{detailError}</p> : null}
        {!detail && !detailError ? <p className="field-hint">Loading usage…</p> : null}
        {detail && detail.breakdown.length === 0 ? <p className="field-hint">No paid usage recorded for this period.</p> : null}
        {detail && detail.breakdown.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th scope="col">Model</th>
                <th scope="col">Provider</th>
                <th scope="col">Work type</th>
                <th scope="col" className="numeric">Requests</th>
                <th scope="col" className="numeric">Spend</th>
              </tr>
            </thead>
            <tbody>
              {detail.breakdown.map((item) => (
                <tr key={`${item.model}-${item.provider}-${item.kind}`}>
                  <td><span className="model-name">{item.model}</span></td>
                  <td>{item.provider}</td>
                  <td>{labelFor(KIND_LABELS, item.kind)}</td>
                  <td className="numeric">{integer.format(item.requests)}</td>
                  <td className="numeric">{formatMoney(item.spend_usd)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
        {detail?.recent_blocks?.length ? (
          <p className="field-hint">
            Last blocked: {formatWhen(detail.recent_blocks[0].created_at)} — {labelFor(REASON_LABELS, detail.recent_blocks[0].reason)}
          </p>
        ) : null}
      </div>
    </div>
  );
}

function EmployeeBudgetTable({ users, month, editable, onSubmit }) {
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState(null);
  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return users.filter((row) => !needle || [row.name, row.email, row.status].filter(Boolean).some((field) => String(field).toLowerCase().includes(needle)));
  }, [users, query]);

  return (
    <article className="console-panel">
      <div className="console-panel-head">
        <div>
          <h2>Employee budgets</h2>
          <p>Monthly spend per employee from LiteLLM spend records, with the budget the AI Router enforces.</p>
        </div>
        <span className="panel-tag">{visible.length} of {users.length}</span>
      </div>
      <div className="toolbar">
        <input className="toolbar-search" type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search by name, email or status" aria-label="Search employee budgets" />
      </div>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Employee</th>
              <th scope="col" className="numeric">Monthly budget</th>
              <th scope="col" className="numeric">Current spend</th>
              <th scope="col" className="numeric">Remaining</th>
              <th scope="col">Usage</th>
              <th scope="col">Status</th>
              <th scope="col">Actions</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((row) => (
              <Fragment key={row.user_id}>
                <tr>
                  <td>
                    <span className="identity-text">
                      <span className="identity-name">{row.name || "Unnamed user"}</span>
                      <span className="identity-email">{row.email}</span>
                    </span>
                  </td>
                  <td className="numeric">
                    {row.monthly_limit_usd == null ? "No limit" : formatMoney(row.monthly_limit_usd)}
                    <span className="cell-note">{limitSourceLabel(row)}</span>
                  </td>
                  <td className="numeric">
                    {formatMoney(row.spend_usd)}
                    <span className="cell-note">{integer.format(row.requests)} requests</span>
                  </td>
                  <td className="numeric">{formatMoney(row.remaining_usd)}</td>
                  <td className="usage-cell">
                    <span className="usage-percent">{formatPercent(row.usage_percent)}</span>
                    <BudgetMeter percent={row.usage_percent} status={row.status} label={`Budget used by ${row.name || row.email}`} />
                  </td>
                  <td><BudgetStatus status={row.status} /></td>
                  <td>
                    <button type="button" className="btn btn-secondary btn-sm" aria-expanded={editing === row.user_id} onClick={() => setEditing(editing === row.user_id ? null : row.user_id)}>
                      {editable ? "Manage" : "Inspect"}
                    </button>
                  </td>
                </tr>
                {editing === row.user_id ? (
                  <tr className="editor-row">
                    <td colSpan={7}>
                      <EmployeeEditor row={row} month={month} editable={editable} onSubmit={onSubmit} onClose={() => setEditing(null)} />
                    </td>
                  </tr>
                ) : null}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </article>
  );
}

function BlockedTable({ rows, users }) {
  const names = useMemo(() => new Map(users.map((user) => [user.user_id, user.name || user.email])), [users]);
  return (
    <article className="console-panel">
      <div className="console-panel-head">
        <div>
          <h2>Blocked requests</h2>
          <p>Paid requests the AI Router refused before any provider call, with the reason.</p>
        </div>
        <span className="panel-tag">Latest {rows.length}</span>
      </div>
      {rows.length === 0 ? (
        <div className="console-empty">
          <span className="console-empty-title">Nothing blocked</span>
          <span className="console-empty-text">Blocked requests appear here as soon as a limit applies.</span>
        </div>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">Employee</th>
                <th scope="col">Reason</th>
                <th scope="col">Work type</th>
                <th scope="col" className="numeric">Used / limit</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>{formatWhen(row.created_at)}</td>
                  <td>{names.get(row.user_id) || row.user_email || (row.user_id ? row.user_id : "System / unattributed")}</td>
                  <td>{labelFor(REASON_LABELS, row.reason)}</td>
                  <td>{labelFor(KIND_LABELS, row.request_kind)}</td>
                  <td className="numeric">
                    {row.spend_usd == null ? "—" : formatMoney(row.spend_usd)} / {row.limit_usd == null ? "—" : formatMoney(row.limit_usd)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </article>
  );
}

function describeValue(value) {
  if (!value) return "—";
  return Object.entries(value)
    .map(([key, item]) => {
      if (key === "monthly_limit_usd") return item == null ? "no limit" : formatMoney(item);
      if (key === "warning_threshold_percent") return `${item}%`;
      if (key === "paid_access_enabled") return item ? "enabled" : "disabled";
      return `${key}: ${item}`;
    })
    .join(", ");
}

function AuditTable({ rows, users }) {
  const names = useMemo(() => new Map(users.map((user) => [user.user_id, user.name || user.email])), [users]);
  return (
    <article className="console-panel">
      <div className="console-panel-head">
        <div>
          <h2>Budget audit log</h2>
          <p>Every administrative budget change: who, what, before and after.</p>
        </div>
        <span className="panel-tag">Latest {rows.length}</span>
      </div>
      {rows.length === 0 ? (
        <div className="console-empty">
          <span className="console-empty-title">No changes yet</span>
          <span className="console-empty-text">Budget changes made from this console are recorded here.</span>
        </div>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">Administrator</th>
                <th scope="col">Change</th>
                <th scope="col">Target</th>
                <th scope="col">Before → after</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>{formatWhen(row.created_at)}</td>
                  <td>{row.admin_email || row.admin_user_id}</td>
                  <td>{labelFor(ACTION_LABELS, row.action)}</td>
                  <td>{row.target_type === "user" ? names.get(row.target_id) || row.target_id : row.target_type === "global" ? "Company" : "Policy"}</td>
                  <td>{describeValue(row.previous_value)} → {describeValue(row.new_value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </article>
  );
}

export default function CostsSection({ refreshToken }) {
  const [month, setMonth] = useState(null);
  const [overview, setOverview] = useState(null);
  const [blocked, setBlocked] = useState([]);
  const [audit, setAudit] = useState([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError("");
    try {
      const [nextOverview, nextBlocked, nextAudit] = await Promise.all([
        loadCostOverview(month),
        loadBlockedRequests(25),
        loadBudgetAudit(25),
      ]);
      setOverview(nextOverview);
      setBlocked(nextBlocked);
      setAudit(nextAudit);
    } catch (failure) {
      setError(failure.message || "AI cost data is unavailable.");
    }
  }, [month]);

  useEffect(() => {
    load();
  }, [load, refreshToken]);

  const submit = useCallback(
    async (action, successText) => {
      setBusy(true);
      setNotice(null);
      try {
        await action();
        setNotice({ tone: "info", text: successText });
        await load();
      } catch (failure) {
        setNotice({ tone: "error", text: failure.message || "The change was not saved." });
      } finally {
        setBusy(false);
      }
    },
    [load],
  );

  if (error && !overview) {
    return (
      <section className="state-panel state-panel--error" role="alert">
        <span className="state-icon">!</span>
        <h2>AI cost data unavailable</h2>
        <p>{error}</p>
        <div className="state-actions">
          <button type="button" className="btn btn-secondary" onClick={load}>Try again</button>
        </div>
      </section>
    );
  }

  if (!overview) {
    return <div className="console-panel"><div className="console-panel-body"><div className="skeleton" style={{ height: 180, width: "100%" }} /></div></div>;
  }

  const { period, global, totals } = overview;
  const editable = period.is_current;
  const months = monthOptions(overview.history, period.month);

  return (
    <>
      <div className="toolbar costs-toolbar">
        <label className="field field--inline">
          <span className="field-label">Budget period</span>
          <select className="field-input" value={period.month} onChange={(event) => setMonth(event.target.value)} aria-label="Budget period">
            {months.map((item) => (
              <option key={item} value={item}>{item}{item === period.month && period.is_current ? " (current)" : ""}</option>
            ))}
          </select>
        </label>
        <span className="field-hint">Calendar month in {period.timezone}. A new month starts a new budget period; history is kept.</span>
        {busy ? <span className="field-hint">Saving…</span> : null}
      </div>

      {notice ? (
        <div className={`notice ${notice.tone === "error" ? "notice--error" : "notice--info"}`} role={notice.tone === "error" ? "alert" : "status"}>
          <span>{notice.text}</span>
        </div>
      ) : null}

      <div className="stat-grid">
        <StatTile label="Spend this period" value={formatMoney(totals.spend_usd)} accent="gold" note={`${integer.format(totals.requests)} successful paid calls`} />
        <StatTile label="Company budget" value={global.monthly_limit_usd == null ? "No limit" : formatMoney(global.monthly_limit_usd)} note={`Status: ${statusLabel(global.status)}`} />
        <StatTile label="Remaining" value={global.remaining_usd == null ? "—" : formatMoney(global.remaining_usd)} accent="blue" note={global.monthly_limit_usd == null ? "Set a company budget to track this" : "Company budget left this period"} />
        <StatTile label="Budget used" value={formatPercent(global.usage_percent)} note={`Warning at ${overview.settings.warning_threshold_percent}%`} />
      </div>

      <div className="console-grid console-grid--two">
        <CompanyBudgetPanel overview={overview} editable={editable} onSubmit={submit} />
        <article className="console-panel">
          <div className="console-panel-head">
            <div>
              <h2>Daily spend</h2>
              <p>Actual cost of successful paid calls per day ({period.timezone}).</p>
            </div>
          </div>
          <DailySpendChart daily={overview.daily} />
        </article>
      </div>

      <div className="console-grid console-grid--two">
        <article className="console-panel">
          <div className="console-panel-head">
            <div>
              <h2>Spend by model</h2>
              <p>Final model alias and provider that ran each paid call, fallbacks included.</p>
            </div>
          </div>
          <div className="console-panel-body">
            <MeterList
              items={overview.by_model.map((row) => ({
                key: `${row.model}-${row.provider}`,
                name: row.model,
                value: row.spend_usd,
                tone: "gold",
                meta: `${row.provider} · ${integer.format(row.requests)} calls`,
              }))}
              formatValue={formatMoney}
              emptyTitle="No paid calls"
              emptyText="Spend by model appears once calls are recorded."
            />
          </div>
        </article>
        <article className="console-panel">
          <div className="console-panel-head">
            <div>
              <h2>Spend by provider and work type</h2>
              <p>Office files and images are tagged by the AI Router; older untagged calls count as chat.</p>
            </div>
          </div>
          <div className="console-panel-body">
            <MeterList
              items={overview.by_provider.map((row) => ({ key: `provider-${row.provider}`, name: row.provider, value: row.spend_usd, meta: `${integer.format(row.requests)} calls` }))}
              formatValue={formatMoney}
              emptyTitle="No providers yet"
              emptyText="Provider spend appears once calls are recorded."
            />
            <MeterList
              items={overview.by_kind.map((row) => ({ key: `kind-${row.kind}`, name: labelFor(KIND_LABELS, row.kind), value: row.spend_usd, tone: "gold", meta: `${integer.format(row.requests)} calls` }))}
              formatValue={formatMoney}
              emptyTitle="No work types yet"
              emptyText="Work-type spend appears once calls are recorded."
            />
          </div>
        </article>
      </div>

      <div className="console-grid">
        <EmployeeBudgetTable users={overview.users} month={period.month} editable={editable} onSubmit={submit} />
      </div>

      {totals.unattributed_spend_usd > 0 ? (
        <div className="notice notice--muted">
          <span>
            <strong>{formatMoney(totals.unattributed_spend_usd)}</strong> ({integer.format(totals.unattributed_requests)} calls) this period is not
            attributed to a current employee: system or benchmark traffic, deleted accounts, or calls recorded while user attribution was
            unavailable. It counts toward the company budget only.
          </span>
        </div>
      ) : null}

      <div className="console-grid console-grid--two">
        <BlockedTable rows={blocked} users={overview.users} />
        <AuditTable rows={audit} users={overview.users} />
      </div>

      <div className="notice notice--info">
        <span>
          Spend is the actual cost LiteLLM recorded for successful provider calls. The AI Router checks the company and employee budgets
          before every paid call — chat, fallback, Office files, image generation and image editing — and briefly holds a small amount for
          requests still running so simultaneous requests cannot spend the same remaining balance. The last request admitted before a limit
          can overshoot it by at most its own cost.
        </span>
      </div>
    </>
  );
}
