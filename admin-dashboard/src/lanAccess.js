export function lanStateLabel(state) {
  if (!state) return "Unavailable";
  return ({
    enabled: "Enabled",
    disabled: "Disabled",
    enabling: "Enabling…",
    disabling: "Disabling…",
    error: "Error",
  })[state.display_status] ?? "Error";
}

export function lanActionLabel(state) {
  return state?.requested_enabled ? "Disable LAN Access" : "Enable LAN Access";
}
