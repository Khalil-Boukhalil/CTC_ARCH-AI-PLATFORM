export const modelPalette = ["#1f5f8b", "#c8962e", "#596f86", "#8a6d3b", "#557a6f"];

const LOCAL_PROVIDERS = new Set(["ollama", "ollama_chat", "vllm", "huggingface_local"]);

export function isLocalProvider(provider) {
  return LOCAL_PROVIDERS.has(String(provider || "").toLowerCase());
}

export function modelColor(index) {
  return modelPalette[index % modelPalette.length];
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
