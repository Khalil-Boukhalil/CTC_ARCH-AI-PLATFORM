import MeterList from "./MeterList";

const numberFormatter = new Intl.NumberFormat("en-US");
const percentFormatter = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });
const costFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 6,
});

/**
 * Where CTC-ARCH's AI work actually runs.
 *
 * `provider` comes from LiteLLM's own `custom_llm_provider` column, so the
 * local/external split is measured, not assumed. If no external provider has
 * ever been used the panel says so explicitly rather than implying one exists.
 */
export default function ProviderPanel({ providers }) {
  const { list, totalRequests, localRequests, externalRequests, hasExternal } = providers;
  const localShare = totalRequests > 0 ? (localRequests / totalRequests) * 100 : 0;
  const externalShare = totalRequests > 0 ? (externalRequests / totalRequests) * 100 : 0;

  return (
    <article className="console-panel">
      <div className="console-panel-head">
        <div>
          <h2>Where requests run</h2>
          <p>
            Successful requests split by the provider LiteLLM actually used. Local providers run on
            CTC-ARCH hardware and are not billed per request.
          </p>
        </div>
      </div>

      <div className="console-panel-body">
        {totalRequests === 0 ? (
          <div className="console-empty">
            <span className="console-empty-title">No recorded requests yet</span>
            <span className="console-empty-text">
              Provider usage appears once employees have sent AI requests through the router.
            </span>
          </div>
        ) : (
          <>
            <div className="split-bar" role="img" aria-label={`${percentFormatter.format(localShare)}% local, ${percentFormatter.format(externalShare)}% external`}>
              <span className="local" style={{ width: `${localShare}%` }} />
              <span className="external" style={{ width: `${externalShare}%` }} />
            </div>

            <div className="split-legend">
              <span className="split-legend-item">
                <span className="split-legend-dot" style={{ background: "var(--ctc-accent)" }} />
                Local (self-hosted)
                <span className="split-legend-value">
                  {numberFormatter.format(localRequests)} · {percentFormatter.format(localShare)}%
                </span>
              </span>
              <span className="split-legend-item">
                <span className="split-legend-dot" style={{ background: "var(--ctc-gold)" }} />
                External (paid API)
                <span className="split-legend-value">
                  {numberFormatter.format(externalRequests)} ·{" "}
                  {percentFormatter.format(externalShare)}%
                </span>
              </span>
            </div>

            {!hasExternal ? (
              <div className="notice notice--muted" style={{ marginTop: 16 }}>
                <span>
                  <strong>All AI runs on CTC-ARCH hardware.</strong> No external paid provider has
                  handled a request, which is why billed spend is zero.
                </span>
              </div>
            ) : null}

            <div style={{ marginTop: 18 }}>
              <MeterList
                items={list.map((item) => ({
                  key: item.provider,
                  name: item.provider === "unattributed" ? "Not attributed by LiteLLM" : item.provider,
                  value: item.requests,
                  tone: item.local ? undefined : "gold",
                  meta: `${item.local ? "Local" : "External"} · ${numberFormatter.format(
                    item.totalTokens,
                  )} tokens · ${costFormatter.format(item.cost)} · ${item.models.length} model${
                    item.models.length === 1 ? "" : "s"
                  }`,
                }))}
                emptyTitle="No provider data"
                emptyText="LiteLLM has not recorded a provider for any request."
              />
            </div>
          </>
        )}
      </div>
    </article>
  );
}
