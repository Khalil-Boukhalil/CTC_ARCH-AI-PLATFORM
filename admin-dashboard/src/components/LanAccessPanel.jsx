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
  const transitioning = lan.display_status === "enabling" || lan.display_status === "disabling";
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
        <span className="budget-status" data-status={lan.display_status === "error" ? "blocked" : lan.effective_enabled ? "normal" : "disabled"}>
          {lanStateLabel(lan)}
        </span>
      </div>
      <div className="console-panel-body">
        <dl className="detail-list">
          <div><dt>Effective state</dt><dd>{lan.effective_enabled ? "Enabled" : "Disabled"}</dd></div>
          <div><dt>Requested state</dt><dd>{lan.requested_enabled ? "Enabled" : "Disabled"}</dd></div>
          <div><dt>Host IP</dt><dd>{lan.controller_host_ip || "Not detected"}</dd></div>
          <div><dt>Allowed network</dt><dd>{lan.controller_subnet || lan.lan_subnet || "Not detected"}</dd></div>
          <div><dt>Controller</dt><dd>{lan.controller_available ? `Online · ${lan.controller_version || "unknown version"}` : "Unavailable"}</dd></div>
        </dl>

        {lan.display_status === "error" ? (
          <div className={`notice ${lan.last_error ? "notice--error" : "notice--info"}`} style={{ marginTop: 14 }}>
            <span>
              {lan.last_error
                ? `The last host operation failed: ${lan.last_error}`
                : "The trusted Windows LAN controller is unavailable. The requested state is not being reported as effective."}
            </span>
          </div>
        ) : transitioning ? (
          <div className="notice notice--info" style={{ marginTop: 14 }}>
            <span>The trusted Windows controller is applying and verifying the requested state.</span>
          </div>
        ) : (
          <div className="notice notice--muted" style={{ marginTop: 14 }}>
            <span>The requested and verified host states match.</span>
          </div>
        )}

        {error ? <p className="field-error" role="alert">{error}</p> : null}
        <div style={{ marginTop: 16 }}>
          <button className={lan.requested_enabled ? "btn btn-danger" : "btn btn-primary"} type="button" disabled={busy || transitioning} onClick={apply}>
            {busy ? "Requesting…" : transitioning ? lanStateLabel(lan) : lanActionLabel(lan)}
          </button>
        </div>
      </div>
    </article>
  );
}
