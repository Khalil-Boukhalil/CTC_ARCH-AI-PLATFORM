import { useState } from "react";

import { lanActionLabel, lanStateLabel } from "../lanAccess";

export default function LanAccessPanel({ access, lan, onChange }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (!access?.is_superadmin) {
    return (
      <article className="console-panel">
        <div className="console-panel-head">
          <div><h2>LAN Access</h2><p>Host network exposure is restricted to SUPERADMIN.</p></div>
          <span className="panel-tag">SUPERADMIN only</span>
        </div>
        <div className="console-panel-body">
          <div className="notice notice--muted"><span>A normal administrator cannot view or change LAN exposure state.</span></div>
        </div>
      </article>
    );
  }

  if (!lan) return null;
  const apply = async () => {
    setBusy(true);
    setError("");
    try {
      await onChange(!lan.requested_enabled);
    } catch (requestError) {
      setError(requestError.message || "Unable to request the LAN state change.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <article className="console-panel">
      <div className="console-panel-head">
        <div>
          <h2>LAN Access</h2>
          <p>Only the reverse-proxy web entry point may be exposed. Internal services stay private.</p>
        </div>
        <span className="budget-status" data-status={lan.effective_enabled ? "normal" : "disabled"}>
          {lanStateLabel(lan)}
        </span>
      </div>
      <div className="console-panel-body">
        <dl className="detail-list">
          <div><dt>Effective state</dt><dd>{lan.effective_enabled ? "Enabled" : "Disabled"}</dd></div>
          <div><dt>Requested state</dt><dd>{lan.requested_enabled ? "Enabled" : "Disabled"}</dd></div>
          <div><dt>Allowed subnet</dt><dd>{lan.lan_subnet || "None"}</dd></div>
        </dl>

        {lan.host_action_required ? (
          <div className={`notice ${lan.last_error ? "notice--error" : "notice--info"}`} style={{ marginTop: 14 }}>
            <span>
              {lan.last_error
                ? `The last host operation failed: ${lan.last_error}`
                : "The request is recorded but is not effective yet."}
              {" "}An administrator must run this fixed host command from elevated PowerShell:
              <code className="command-block">{lan.host_command}</code>
            </span>
          </div>
        ) : (
          <div className="notice notice--muted" style={{ marginTop: 14 }}>
            <span>The requested and verified host states match.</span>
          </div>
        )}

        {error ? <p className="field-error" role="alert">{error}</p> : null}
        <div style={{ marginTop: 16 }}>
          <button className={lan.requested_enabled ? "btn btn-danger" : "btn btn-primary"} type="button" disabled={busy} onClick={apply}>
            {busy ? "Recording…" : lanActionLabel(lan)}
          </button>
        </div>
      </div>
    </article>
  );
}
