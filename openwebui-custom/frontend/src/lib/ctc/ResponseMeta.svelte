<script lang="ts">
	/**
	 * Compact response metadata rendered under an assistant message.
	 *
	 * Shows the model that actually answered (the AI Router's safe display
	 * alias preserved by `ctc-model-attribution.patch` as `message.actualModel`,
	 * which already reflects any fallback), the time, and token usage when the
	 * backend supplied it. Display only — nothing here changes what is stored.
	 */
	import dayjs from '$lib/dayjs';
	import Icon from './Icon.svelte';

	export let message: {
		actualModel?: string;
		workProductModel?: string;
		workProductType?: string;
		timestamp?: number;
		usage?: Record<string, any> | null;
		done?: boolean;
		error?: any;
	};

	$: displayedModel = message?.workProductModel ?? message?.actualModel;

	$: usage = message?.usage ?? null;
	$: totalTokens =
		usage?.total_tokens ??
		(typeof usage?.prompt_tokens === 'number' && typeof usage?.completion_tokens === 'number'
			? usage.prompt_tokens + usage.completion_tokens
			: null);
	$: durationSeconds =
		typeof usage?.total_duration === 'number'
			? usage.total_duration / 1e9
			: typeof usage?.response_duration === 'number'
				? usage.response_duration
				: null;

	const fmt = new Intl.NumberFormat();
</script>

{#if displayedModel && !message?.error}
	<div class="ctc-response-meta" data-testid="ctc-model-used">
		<span class="ctc-response-meta-item">
			<span class="ctc-response-meta-label">Model used:</span>
			<span class="ctc-response-meta-model" title="The model that produced the requested work product or, for normal chat, the final responding model">
				{displayedModel}
			</span>
		</span>

		{#if message.timestamp}
			<span class="ctc-response-meta-sep" aria-hidden="true"></span>
			<span class="ctc-response-meta-item" title={dayjs(message.timestamp * 1000).format('LLLL')}>
				<Icon name="clock" size={12} />
				{dayjs(message.timestamp * 1000).format('HH:mm')}
			</span>
		{/if}

		{#if totalTokens}
			<span class="ctc-response-meta-sep" aria-hidden="true"></span>
			<span class="ctc-response-meta-item ctc-num" title="Total tokens reported by the provider">
				{fmt.format(totalTokens)} tokens
			</span>
		{/if}

		{#if durationSeconds && durationSeconds > 0}
			<span class="ctc-response-meta-sep" aria-hidden="true"></span>
			<span class="ctc-response-meta-item ctc-num">{durationSeconds.toFixed(1)} s</span>
		{/if}
	</div>
{/if}
