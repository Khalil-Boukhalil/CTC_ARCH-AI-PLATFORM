export function lanStateLabel(state) {
  if (!state) return "Unavailable";
  if (state.host_action_required) {
    return state.requested_enabled ? "Enable requested" : "Disable requested";
  }
  return state.effective_enabled ? "Enabled" : "Disabled";
}

export function lanActionLabel(state) {
  return state?.requested_enabled ? "Disable LAN Access" : "Enable LAN Access";
}
