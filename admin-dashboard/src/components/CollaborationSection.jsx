import MeterList from "./MeterList";
import StatTile from "./StatTile";
import Unavailable from "./Unavailable";

const numberFormatter = new Intl.NumberFormat("en-US");

/**
 * Collaboration reporting, rendered strictly from the existing
 * /admin/collaboration/analytics payload:
 *
 *   totals { active_projects, archived_projects, memberships,
 *            shared_chats, shared_messages, ai_requests }
 *   ai_by_project  [{ project_id, ai_requests }]   (no project names)
 *   ai_by_employee [{ user_id, name, ai_requests }]
 *   cost_note
 *
 * Files, reactions, mentions and notification counts exist in the database but
 * are not part of this response, so they are reported as unavailable rather
 * than fetched through employee-scoped endpoints an administrator may not be a
 * member of.
 */
export default function CollaborationSection({ collaboration, error }) {
  if (!collaboration) {
    return (
      <article className="console-panel">
        <div className="console-panel-head">
          <div>
            <h2>Collaboration</h2>
            <p>Shared projects reporting from the collaboration analytics endpoint.</p>
          </div>
        </div>
        <div className="console-panel-body">
          <div className="notice">
            <span>
              <strong>Collaboration analytics is not available right now.</strong>{" "}
              {error || "The endpoint did not respond."} The rest of this console is unaffected.
            </span>
          </div>
        </div>
      </article>
    );
  }

  const totals = collaboration.totals ?? {};
  const byEmployee = (collaboration.ai_by_employee ?? []).filter((row) => row.ai_requests > 0);
  const projectsWithAi = (collaboration.ai_by_project ?? []).filter((row) => row.ai_requests > 0);

  return (
    <>
      <div className="stat-grid">
        <StatTile
          label="Active projects"
          value={numberFormatter.format(totals.active_projects ?? 0)}
          accent="blue"
        />
        <StatTile
          label="Archived projects"
          value={numberFormatter.format(totals.archived_projects ?? 0)}
        />
        <StatTile
          label="Memberships"
          value={numberFormatter.format(totals.memberships ?? 0)}
          note="Total project memberships across all employees"
        />
        <StatTile
          label="Shared chats"
          value={numberFormatter.format(totals.shared_chats ?? 0)}
        />
        <StatTile
          label="Employee messages"
          value={numberFormatter.format(totals.shared_messages ?? 0)}
        />
        <StatTile
          label="Shared AI requests"
          value={numberFormatter.format(totals.ai_requests ?? 0)}
          accent="gold"
          note={`Across ${numberFormatter.format(projectsWithAi.length)} project${
            projectsWithAi.length === 1 ? "" : "s"
          }`}
        />
      </div>

      <div className="console-grid console-grid--sidebar">
        <article className="console-panel">
          <div className="console-panel-head">
            <div>
              <h2>Shared AI use by employee</h2>
              <p>
                Employees who have asked CTC-ARCH AI for a response inside a shared project.
                Attribution comes from the collaboration AI job records.
              </p>
            </div>
            <span className="panel-tag">{byEmployee.length} employees</span>
          </div>
          <div className="console-panel-body">
            <MeterList
              items={byEmployee.map((row) => ({
                key: row.user_id ?? row.name,
                name: row.name || "Unnamed employee",
                value: row.ai_requests,
                meta: `${numberFormatter.format(row.ai_requests)} shared AI request${
                  row.ai_requests === 1 ? "" : "s"
                }`,
              }))}
              emptyTitle="No shared AI usage yet"
              emptyText="Once employees use AI inside a shared project, participation appears here."
            />
          </div>
        </article>

        <div className="notice-stack">
          {collaboration.cost_note ? (
            <div className="notice notice--info">
              <span>
                <strong>Project cost is not reported.</strong> {collaboration.cost_note}
              </span>
            </div>
          ) : null}

          <Unavailable
            title="Files, reactions and mentions"
            reason="These are recorded by the collaboration backend, but the administrator analytics endpoint does not return them."
            requires="Extending /admin/collaboration/analytics to aggregate project_files, message_reactions and notifications."
          />

          <Unavailable
            title="Project names for AI usage"
            reason="AI usage per project is returned as project identifiers only, with no project name, so ranking projects by name is not possible without exposing raw identifiers."
            requires="Joining the project name into the ai_by_project aggregate."
          />
        </div>
      </div>
    </>
  );
}
