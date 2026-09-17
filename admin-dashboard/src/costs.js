/**
 * Pure presentation helpers for AI Costs & Limits.
 *
 * Every status and number comes from /admin/costs/*; these helpers only turn
 * backend values into labels. Budget enforcement is server-side (AI Router),
 * nothing here decides whether a request is allowed.
 */

export const STATUS_LABELS = {
  normal: "Normal",
  warning: "Warning",
  blocked: "Blocked",
  unlimited: "No limit",
  disabled: "Paid AI off",
};

export const KIND_LABELS = {
  chat: "Chat",
  artifact: "Office files",
  image_generation: "Image generation",
  image_edit: "Image editing",
};

export const REASON_LABELS = {
  user_limit: "Employee monthly budget reached",
  user_disabled: "Employee paid AI access disabled",
  global_limit: "Company monthly budget reached",
  global_paused: "Paid AI paused for everyone",
  unavailable: "Budget service unavailable (failed closed)",
};

export const ACTION_LABELS = {
  user_budget_set: "Employee budget set",
  user_budget_changed: "Employee budget changed",
  user_budget_removed: "Employee budget removed (uses default)",
  user_budget_reset: "Employee overrides reset",
  user_paid_access_enabled: "Employee paid AI enabled",
  user_paid_access_disabled: "Employee paid AI disabled",
  global_budget_set: "Company budget set",
  global_budget_changed: "Company budget changed",
  global_budget_removed: "Company budget removed",
  global_paid_access_enabled: "Paid AI resumed for everyone",
  global_paid_access_disabled: "Paid AI paused for everyone",
  warning_threshold_changed: "Warning threshold changed",
  default_user_budget_set: "Default employee budget set",
  default_user_budget_changed: "Default employee budget changed",
  default_user_budget_removed: "Default employee budget removed",
};

export function statusLabel(status) {
  return STATUS_LABELS[status] ?? status ?? "Unknown";
}

export function labelFor(map, key) {
  return map[key] ?? key ?? "—";
}

/**
 * Parse an administrator's budget input. An empty field means "no limit".
 * Returns { ok: true, value } or { ok: false, error }.
 */
export function parseBudgetInput(text) {
  const trimmed = String(text ?? "").trim().replace(/^\$/, "");
  if (trimmed === "") return { ok: true, value: null };
  if (!/^\d+(\.\d{1,4})?$/.test(trimmed)) {
    return { ok: false, error: "Enter an amount in USD, e.g. 20 or 12.50, or leave empty for no limit." };
  }
  const value = Number(trimmed);
  if (value > 1_000_000) return { ok: false, error: "The maximum monthly budget is $1,000,000." };
  return { ok: true, value };
}

export function parseThresholdInput(text) {
  const trimmed = String(text ?? "").trim().replace(/%$/, "");
  if (!/^\d+(\.\d{1,2})?$/.test(trimmed)) return { ok: false, error: "Enter a percentage between 1 and 100." };
  const value = Number(trimmed);
  if (value <= 0 || value > 100) return { ok: false, error: "Enter a percentage between 1 and 100." };
  return { ok: true, value };
}

export function limitSourceLabel(row) {
  if (row.limit_source === "user") return "Individual budget";
  if (row.limit_source === "default") return "Company default";
  return "No limit";
}

/** Width for a usage meter, capped so an overshoot never breaks layout. */
export function meterWidth(usagePercent) {
  if (usagePercent == null || Number.isNaN(usagePercent)) return "0%";
  return `${Math.max(0, Math.min(100, usagePercent))}%`;
}

export function monthOptions(history, currentMonth) {
  const months = new Set((history ?? []).map((row) => row.month));
  if (currentMonth) months.add(currentMonth);
  return [...months].sort().reverse();
}
