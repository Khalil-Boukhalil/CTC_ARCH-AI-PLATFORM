"""Add AI cost budgets, in-flight holds, blocked-request log and audit log.

Additive only: a new `ctc_budget` schema. LiteLLM spend logs stay the source of
truth for completed paid calls and are never modified by this migration.

Revision ID: 0004_cost_budgets
Revises: 0003_collaboration_v3
"""
from alembic import op

revision = "0004_cost_budgets"
down_revision = "0003_collaboration_v3"
branch_labels = None
depends_on = None


# Kept as a module constant so the budget integration tests can build the exact
# same schema in a throwaway PostgreSQL instance.
UPGRADE_SQL = """
    CREATE SCHEMA IF NOT EXISTS ctc_budget;

    CREATE TABLE ctc_budget.settings (
        id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
        warning_threshold_percent numeric(5,2) NOT NULL DEFAULT 80
            CHECK (warning_threshold_percent > 0 AND warning_threshold_percent <= 100),
        default_user_monthly_limit_usd numeric(12,4)
            CHECK (default_user_monthly_limit_usd IS NULL OR default_user_monthly_limit_usd >= 0),
        period_timezone text NOT NULL DEFAULT 'UTC',
        version integer NOT NULL DEFAULT 1,
        updated_at timestamptz NOT NULL DEFAULT now(),
        updated_by text
    );
    INSERT INTO ctc_budget.settings (id) VALUES (1) ON CONFLICT DO NOTHING;

    -- One row per budget scope. 'global' uses scope_key '*'; 'user' uses the
    -- Open WebUI user id. Provider/model limits can be added later by widening
    -- the CHECK constraint without reshaping the table.
    CREATE TABLE ctc_budget.limits (
        scope_type varchar(16) NOT NULL CHECK (scope_type IN ('global', 'user')),
        scope_key text NOT NULL,
        monthly_limit_usd numeric(12,4) CHECK (monthly_limit_usd IS NULL OR monthly_limit_usd >= 0),
        paid_access_enabled boolean NOT NULL DEFAULT true,
        version integer NOT NULL DEFAULT 1,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        updated_by text,
        PRIMARY KEY (scope_type, scope_key)
    );

    -- In-flight holds taken by the AI Router before a paid provider call. They
    -- stop counting once LiteLLM's spend row for the same call id exists, once
    -- the call failed, or once they expire.
    CREATE TABLE ctc_budget.reservations (
        id uuid PRIMARY KEY,
        user_id text,
        request_kind varchar(32) NOT NULL,
        model_alias text,
        request_id text,
        hold_usd numeric(12,6) NOT NULL CHECK (hold_usd >= 0),
        actual_cost_usd numeric(12,6),
        status varchar(16) NOT NULL CHECK (status IN ('active', 'completed', 'released')),
        created_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz NOT NULL,
        completed_at timestamptz
    );
    CREATE INDEX reservations_created_idx ON ctc_budget.reservations (created_at);
    CREATE INDEX reservations_user_created_idx ON ctc_budget.reservations (user_id, created_at);

    CREATE TABLE ctc_budget.blocked_requests (
        id bigserial PRIMARY KEY,
        user_id text,
        user_email text,
        reason varchar(32) NOT NULL,
        request_kind varchar(32) NOT NULL,
        model_alias text,
        period varchar(7),
        spend_usd numeric(14,6),
        limit_usd numeric(12,4),
        request_id text,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX blocked_requests_created_idx ON ctc_budget.blocked_requests (created_at DESC);

    CREATE TABLE ctc_budget.audit_log (
        id bigserial PRIMARY KEY,
        admin_user_id text NOT NULL,
        admin_email text,
        action varchar(64) NOT NULL,
        target_type varchar(16) NOT NULL,
        target_id text,
        previous_value jsonb,
        new_value jsonb,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX audit_log_created_idx ON ctc_budget.audit_log (created_at DESC);

    -- Calendar-month budget period in the configured IANA time zone.
    CREATE FUNCTION ctc_budget.period_bounds(p_at timestamptz, p_timezone text)
    RETURNS TABLE (period text, period_start timestamptz, period_end timestamptz)
    LANGUAGE sql STABLE AS $fn$
        SELECT
            to_char(p_at AT TIME ZONE p_timezone, 'YYYY-MM'),
            date_trunc('month', p_at AT TIME ZONE p_timezone) AT TIME ZONE p_timezone,
            (date_trunc('month', p_at AT TIME ZONE p_timezone) + interval '1 month') AT TIME ZONE p_timezone
    $fn$;

    -- The single definition of "budget used" shared by the AI Router
    -- (enforcement) and the Admin API (reporting).
    --   committed_usd: actual successful spend recorded by LiteLLM (UTC timestamps).
    --   in_flight_usd: holds for calls LiteLLM has not recorded yet. A hold stops
    --   counting as soon as a successful spend row carries its call id, so a
    --   completed call is never counted twice once LiteLLM has written it.
    -- p_user_id NULL means company-wide.
    CREATE FUNCTION ctc_budget.period_usage(
        p_user_id text, p_start timestamptz, p_end timestamptz,
        p_now timestamptz, p_grace_seconds integer
    )
    RETURNS TABLE (committed_usd numeric, in_flight_usd numeric)
    LANGUAGE sql STABLE AS $fn$
        SELECT
            (SELECT COALESCE(SUM(s.spend), 0)::numeric
               FROM "LiteLLM_SpendLogs" s
              WHERE s."startTime" >= (p_start AT TIME ZONE 'UTC')
                AND s."startTime" < (p_end AT TIME ZONE 'UTC')
                AND s.status = 'success'
                AND (p_user_id IS NULL OR s.metadata->>'user_api_key_user_id' = p_user_id)),
            (SELECT COALESCE(SUM(COALESCE(r.actual_cost_usd, r.hold_usd)), 0)::numeric
               FROM ctc_budget.reservations r
              WHERE r.created_at >= p_start AND r.created_at < p_end
                AND (p_user_id IS NULL OR r.user_id = p_user_id)
                AND ((r.status = 'active' AND r.expires_at > p_now)
                     OR (r.status = 'completed'
                         AND r.completed_at > p_now - make_interval(secs => p_grace_seconds)))
                AND NOT EXISTS (
                    SELECT 1 FROM "LiteLLM_SpendLogs" s
                     WHERE s."startTime" >= ((r.created_at - interval '5 minutes') AT TIME ZONE 'UTC')
                       AND s.status = 'success'
                       AND left(s.metadata->>'litellm_call_id', 36) = r.id::text))
    $fn$;
"""


def upgrade():
    op.execute(UPGRADE_SQL)


def downgrade():
    # Budget configuration and audit history are operational records; dropping
    # them must be a deliberate manual action, never an automatic downgrade.
    raise RuntimeError("0004_cost_budgets is not automatically reversible")
