/**
 * Single place where the console talks to the Admin API.
 *
 * Every value rendered by the dashboard must originate here, from one of the
 * three existing administrator endpoints. Nothing in this file invents,
 * extrapolates or estimates a metric that the backend does not return.
 *
 *   GET /admin/usage                    per-employee request/token/cost totals
 *   GET /admin/model-usage              models, providers, per-employee model mix
 *   GET /admin/admin/collaboration/...  collaboration totals + AI by employee
 *
 * Authorization stays entirely server-side: these are cookie/bearer protected
 * by `require_admin_user`. The console only reacts to 401/403, it never decides
 * who is an administrator.
 */

const adminApiUrl = import.meta.env.VITE_ADMIN_API_URL || "/admin-api";

const REQUEST_OPTIONS = {
  method: "GET",
  credentials: "include",
  headers: { Accept: "application/json" },
};

/** A dependency the console can actually observe from its own API calls. */
function dependency(name, description, state, detail) {
  return { name, description, state, detail };
}

export async function loadConsoleData() {
  const [usageResponse, modelResponse, collaborationResponse, accessResponse, videoUsageResponse] = await Promise.all([
    fetch(`${adminApiUrl}/admin/usage`, REQUEST_OPTIONS),
    fetch(`${adminApiUrl}/admin/model-usage`, REQUEST_OPTIONS),
    // Collaboration analytics is allowed to fail independently: the rest of the
    // console is still useful without it.
    fetch(`${adminApiUrl}/admin/collaboration/analytics`, REQUEST_OPTIONS).catch(() => null),
    fetch(`${adminApiUrl}/admin/platform/access`, REQUEST_OPTIONS),
    fetch(`${adminApiUrl}/admin/videos/usage`, REQUEST_OPTIONS).catch(() => null),
  ]);

  const deniedResponse = [usageResponse, modelResponse, accessResponse].find(
    (item) => item.status === 401 || item.status === 403,
  );
  if (deniedResponse?.status === 401) {
    const error = new Error(
      "Sign in to Open WebUI with an administrator account, then refresh this page.",
    );
    error.kind = "unauthenticated";
    throw error;
  }
  if (deniedResponse?.status === 403) {
    const error = new Error("Your Open WebUI account does not have administrator access.");
    error.kind = "forbidden";
    throw error;
  }

  if (!usageResponse.ok) {
    const body = await usageResponse.json().catch(() => ({}));
    throw new Error(body.detail || `Admin API returned HTTP ${usageResponse.status}`);
  }
  if (!modelResponse.ok) {
    const body = await modelResponse.json().catch(() => ({}));
    throw new Error(body.detail || `Model analytics API returned HTTP ${modelResponse.status}`);
  }
  if (!accessResponse.ok) {
    const body = await accessResponse.json().catch(() => ({}));
    throw new Error(body.detail || `Platform access API returned HTTP ${accessResponse.status}`);
  }

  const users = await usageResponse.json();
  const modelUsage = await modelResponse.json();
  const access = await accessResponse.json();
  if (!Array.isArray(users) || !Array.isArray(modelUsage.models) || !Array.isArray(modelUsage.users)) {
    throw new Error("Admin API returned an unexpected response.");
  }

  let collaboration = null;
  let collaborationError = null;
  if (collaborationResponse && collaborationResponse.ok) {
    collaboration = await collaborationResponse.json().catch(() => null);
  } else if (collaborationResponse) {
    collaborationError = `Collaboration analytics returned HTTP ${collaborationResponse.status}`;
  } else {
    collaborationError = "Collaboration analytics is unreachable";
  }

  let lan = null;
  if (access.is_superadmin) {
    lan = await superadminRequest("/lan");
  }

  let videoUsage = [];
  if (videoUsageResponse?.ok) {
    const payload = await videoUsageResponse.json().catch(() => []);
    videoUsage = Array.isArray(payload) ? payload : [];
  }

  return {
    users,
    modelUsage,
    access,
    lan,
    collaboration,
    videoUsage,
    collaborationError,
    dependencies: deriveDependencies({ collaborationResponse }),
  };
}

/**
 * Health the console can legitimately infer from the responses it just made.
 *
 * `/admin/usage` fails with a 503 whose detail names the failing dependency, so
 * a successful call is genuine evidence that the Admin API, the LiteLLM spend
 * database and the Open WebUI user service all responded. Nothing else in the
 * stack is observable from here, and those services are reported as such rather
 * than guessed at.
 */
function deriveDependencies({ collaborationResponse }) {
  const observed = [
    dependency(
      "Admin API",
      "Served this dashboard's analytics request",
      "operational",
      "Responded successfully",
    ),
    dependency(
      "LiteLLM usage database",
      "PostgreSQL spend logs behind /admin/usage",
      "operational",
      "Usage query returned data",
    ),
    dependency(
      "Open WebUI user service",
      "Employee directory joined to usage",
      "operational",
      "User directory returned data",
    ),
    dependency(
      "Collaboration analytics",
      "Shared projects reporting",
      collaborationResponse?.ok ? "operational" : "degraded",
      collaborationResponse?.ok
        ? "Responded successfully"
        : "Did not respond to this dashboard",
    ),
  ];

  // Services that are part of the platform but that this dashboard has no
  // endpoint for. Listed explicitly so the gap is visible rather than implied.
  const notObservable = [
    ["Redis", "Realtime fan-out and presence"],
    ["AI Router", "Model routing in front of LiteLLM"],
    ["Collaboration worker", "Durable AI job processing"],
    ["Reverse proxy", "TLS termination and routing"],
    ["Admin dashboard", "This application"],
  ].map(([name, description]) =>
    dependency(name, description, "unknown", "No health endpoint available to this dashboard"),
  );

  return { observed, notObservable };
}

/** Merge the two employee-shaped payloads into one row per employee. */
export function buildEmployeeRows(users, modelUsageUsers) {
  const byId = new Map(modelUsageUsers.map((user) => [user.user_id, user]));
  return users.map((user) => {
    const detail = byId.get(user.user_id);
    return {
      ...user,
      models: detail?.models ?? [],
      mostUsedModel: detail?.most_used_model ?? null,
    };
  });
}

/* ---- AI Costs & Limits ------------------------------------------------------------
 * Reads and admin-only mutations for /admin/costs. The Admin API re-checks the
 * administrator role on every call and audits every change; the AI Router is
 * the only place budgets are enforced.
 */

async function costsRequest(path, { method = "GET", body } = {}) {
  const response = await fetch(`${adminApiUrl}/admin/costs${path}`, {
    method,
    credentials: "include",
    headers: body === undefined ? { Accept: "application/json" } : { Accept: "application/json", "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(payload.detail)
      ? payload.detail.map((item) => item.msg).join("; ")
      : payload.detail;
    const error = new Error(detail || `Costs API returned HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return payload;
}

async function superadminRequest(path, { method = "GET", body } = {}) {
  const response = await fetch(`${adminApiUrl}/admin/superadmin${path}`, {
    method,
    credentials: "include",
    headers: body === undefined ? { Accept: "application/json" } : { Accept: "application/json", "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(payload.detail) ? payload.detail.map((item) => item.msg).join("; ") : payload.detail;
    const error = new Error(detail || `SUPERADMIN API returned HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return payload;
}

export function updateLanAccess(enabled) {
  return superadminRequest("/lan", { method: "PUT", body: { enabled } });
}

export function loadLanAccess() {
  return superadminRequest("/lan");
}

export function loadCostOverview(month) {
  return costsRequest(`/overview${month ? `?month=${encodeURIComponent(month)}` : ""}`);
}

export function loadUserCostDetail(userId, month) {
  return costsRequest(`/users/${encodeURIComponent(userId)}${month ? `?month=${encodeURIComponent(month)}` : ""}`);
}

export function loadBlockedRequests(limit = 50) {
  return costsRequest(`/blocked?limit=${limit}`);
}

export function loadBudgetAudit(limit = 100) {
  return costsRequest(`/audit?limit=${limit}`);
}

export function updateBudgetSettings(changes) {
  return costsRequest("/settings", { method: "PUT", body: changes });
}

export function updateGlobalBudget(changes) {
  return costsRequest("/global", { method: "PUT", body: changes });
}

export function updateUserBudget(userId, changes) {
  return costsRequest(`/users/${encodeURIComponent(userId)}`, { method: "PUT", body: changes });
}

export function resetUserBudget(userId) {
  return costsRequest(`/users/${encodeURIComponent(userId)}`, { method: "DELETE" });
}
