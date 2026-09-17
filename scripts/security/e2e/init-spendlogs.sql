-- Minimal stand-in for LiteLLM's spend log table (the real one is created by LiteLLM).
-- The Admin API migration 0004 builds the ctc_budget schema on top of it.
CREATE TABLE "LiteLLM_SpendLogs" (
    request_id text PRIMARY KEY,
    call_type text NOT NULL DEFAULT 'acompletion',
    spend double precision NOT NULL DEFAULT 0,
    "startTime" timestamp(3) NOT NULL,
    model text NOT NULL DEFAULT '',
    model_group text DEFAULT '',
    custom_llm_provider text DEFAULT '',
    metadata jsonb DEFAULT '{}'::jsonb,
    status text
);
