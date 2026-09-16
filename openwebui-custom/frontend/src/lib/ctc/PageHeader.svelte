<script lang="ts">
	/**
	 * Standard page header for CTC-owned screens.
	 *
	 * Provides the sidebar toggle on mobile, a breadcrumb-style eyebrow, the
	 * page title, an optional status slot and an actions slot. Fixed height so
	 * every screen shares the same top line.
	 */
	import { getContext } from 'svelte';
	import { mobile, showSidebar } from '$lib/stores';
	import Icon from './Icon.svelte';

	const i18n = getContext('i18n');

	export let eyebrow = '';
	export let title = '';
	/** Optional short description; rendered as a title attribute so the header stays one line. */
	export let subtitle = '';
</script>

<header class="ctc-page-header">
	<div class="ctc-page-header-lead">
		{#if $mobile}
			<button
				type="button"
				class="ctc-icon-btn"
				aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
				on:click={() => showSidebar.set(!$showSidebar)}
			>
				<Icon name="panel" size={16} />
			</button>
		{/if}
		<div class="min-w-0">
			{#if eyebrow}
				<div class="ctc-page-eyebrow">{eyebrow}</div>
			{/if}
			<div class="flex min-w-0 items-center gap-2">
				<h1 class="ctc-page-title ctc-truncate" title={subtitle || undefined}>{title}</h1>
				<slot name="status" />
			</div>
		</div>
	</div>
	<div class="ctc-page-header-actions">
		<slot name="actions" />
	</div>
</header>
