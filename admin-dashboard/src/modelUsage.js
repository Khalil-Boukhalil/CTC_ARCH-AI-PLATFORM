export const modelPalette = ["#1f5f8b", "#c8962e", "#596f86", "#8a6d3b", "#557a6f"];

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

