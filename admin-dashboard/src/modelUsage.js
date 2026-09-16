/**
 * Categorical chart palette.
 *
 * Five hues in a fixed order (validated for colour-vision deficiency and
 * contrast on both surfaces). Colour follows the entity's position in the
 * list, never its rank; any series beyond the fifth is folded into "Other".
 */
export const modelPalette = ["#1c63a6", "#c98a26", "#189b7c", "#8b5cd6", "#cf4b3c"];
export const modelPaletteDark = ["#4a8fc9", "#b98a34", "#38a985", "#9878cf", "#cf6d5a"];
export const otherColor = "#8a97a5";
export const otherColorDark = "#7c8a98";
export const MAX_SERIES = modelPalette.length;
export const OTHER_LABEL = "Other";

const LOCAL_PROVIDERS = new Set(["ollama", "ollama_chat", "vllm", "huggingface_local"]);

export function isLocalProvider(provider) {
  return LOCAL_PROVIDERS.has(String(provider || "").toLowerCase());
}

export function modelColor(index, dark = false) {
  const palette = dark ? modelPaletteDark : modelPalette;
  if (index >= palette.length) return dark ? otherColorDark : otherColor;
  return palette[index];
}

export function modelNames(models) {
  return models.map((model) => model.model);
}

export function requestsForModel(user, modelName) {
  return user.models.find((model) => model.model === modelName)?.requests || 0;
}

export function buildEmployeeModelChartData(users, models) {
  const names = modelNames(models);
  return users.map((user) => ({
    name: user.name || user.email || "Unnamed user",
    ...Object.fromEntries(names.map((name) => [name, requestsForModel(user, name)])),
  }));
}

/**
 * Keep the busiest `MAX_SERIES` models as their own series and fold the rest
 * into a single "Other" series so the stacked chart never invents a sixth hue.
 * Returns `{ series, data }` where `series` is the ordered list of keys.
 */
export function foldModelSeries(users, models) {
  const ranked = [...models].sort((a, b) => (b.requests ?? 0) - (a.requests ?? 0));
  const kept = ranked.slice(0, MAX_SERIES).map((model) => model.model);
  const folded = ranked.slice(MAX_SERIES).map((model) => model.model);
  const series = folded.length ? [...kept, OTHER_LABEL] : kept;

  const data = users.map((user) => {
    const row = { name: user.name || user.email || "Unnamed user" };
    for (const name of kept) row[name] = requestsForModel(user, name);
    if (folded.length) {
      row[OTHER_LABEL] = folded.reduce((sum, name) => sum + requestsForModel(user, name), 0);
    }
    return row;
  });

  return { series, data, folded };
}

/** Normalize the exact provider-grain aggregates returned by the Admin API. */
export function summariseProviders(providerRows) {
  const list = providerRows
    .map((item) => ({
      provider: item.provider || "unattributed",
      local: isLocalProvider(item.provider),
      requests: item.requests,
      totalTokens: item.total_tokens,
      cost: item.cost,
      models: item.models || [],
    }))
    .sort((a, b) => b.requests - a.requests);
  const totalRequests = list.reduce((sum, item) => sum + item.requests, 0);
  const localRequests = list
    .filter((item) => item.local)
    .reduce((sum, item) => sum + item.requests, 0);

  return {
    list,
    totalRequests,
    localRequests,
    externalRequests: totalRequests - localRequests,
    hasExternal: list.some((item) => !item.local && item.provider !== "unattributed"),
    totalCost: list.reduce((sum, item) => sum + item.cost, 0),
  };
}
