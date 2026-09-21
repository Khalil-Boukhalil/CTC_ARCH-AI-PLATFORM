import Unavailable from "./Unavailable";
import LanAccessPanel from "./LanAccessPanel";

/**
 * Platform status, limited to what this dashboard can genuinely observe.
 *
 * `/admin/usage` fails with a 503 that names its failing dependency, so a
 * successful refresh is real evidence that the Admin API, the LiteLLM spend
 * database and the Open WebUI user directory all answered. Everything else in
 * the nine-service stack has no endpoint reachable from the browser, and is
 * listed as unknown rather than shown as green.
 */
export default function SystemSection({ dependencies, lastUpdated, access, lan, onLanChange }) {
  const { observed, notObservable } = dependencies;

  return (
    <>
      <div className="console-grid">
        <LanAccessPanel access={access} lan={lan} onChange={onLanChange} />
      </div>
      <div className="console-grid console-grid--two">
        <article className="console-panel">
          <div className="console-panel-head">
            <div>
              <h2>Observed from this dashboard</h2>
              <p>
                Confirmed by the most recent analytics refresh
                {lastUpdated
                  ? ` at ${lastUpdated.toLocaleTimeString([], {
                      hour: "2-digit",
                      minute: "2-digit",
                    })}`
                  : ""}
                . These are live results, not a separate health check.
              </p>
            </div>
          </div>
          <div className="console-panel-body">
            <div className="status-list">
              {observed.map((item) => (
                <div className="status-row" data-state={item.state} key={item.name}>
                  <span className="status-dot" aria-hidden="true" />
                  <span>
                    <span className="status-name">{item.name}</span>
                    <span className="status-desc"> — {item.description}</span>
                  </span>
                  <span className="status-detail">{item.detail}</span>
                </div>
              ))}
            </div>
          </div>
        </article>

        <article className="console-panel">
          <div className="console-panel-head">
            <div>
              <h2>Not observable from the browser</h2>
              <p>
                Part of the platform, but with no health endpoint exposed through the reverse proxy.
                Status here would be a guess, so none is shown.
              </p>
            </div>
          </div>
          <div className="console-panel-body">
            <div className="status-list">
              {notObservable.map((item) => (
                <div className="status-row" data-state={item.state} key={item.name}>
                  <span className="status-dot" aria-hidden="true" />
                  <span>
                    <span className="status-name">{item.name}</span>
                    <span className="status-desc"> — {item.description}</span>
                  </span>
                  <span className="status-detail">Unknown</span>
                </div>
              ))}
            </div>
            <div className="notice notice--muted" style={{ marginTop: 14 }}>
              <span>
                Container health for all nine services is reported by Docker and is available with{" "}
                <strong>docker compose ps</strong> on the host.
              </span>
            </div>
          </div>
        </article>
      </div>

      <div className="console-grid console-grid--two">
        <Unavailable
          title="AI job pipeline (pending, running, failed, cancelled)"
          reason="The collaboration backend records a status for every durable AI job, but the administrator analytics endpoint returns only the total number of AI requests, with no status breakdown."
          requires="Adding a status aggregate over ctc_collab.ai_jobs to the existing analytics endpoint."
        />
        <Unavailable
          title="Organisation-wide activity and audit feed"
          reason="Durable audit events are recorded per project and are only readable through the project activity endpoint, which requires membership of that project. An administrator is not automatically a member, so there is no safe organisation-wide feed to display."
          requires="An administrator-scoped audit endpoint that does not depend on project membership."
        />
      </div>
    </>
  );
}
