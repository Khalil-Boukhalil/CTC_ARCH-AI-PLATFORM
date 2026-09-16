<script lang="ts">
	/**
	 * CTC ARCH home: what the platform can do, and where the employee left off.
	 *
	 * Every action here uses the existing composer contract
	 * (`onSelect({ type: 'prompt', data })`) — the prompt is inserted into the
	 * composer for the employee to complete or attach files to. Nothing calls a
	 * new API. Recent conversations and projects come from the stores the
	 * sidebar already populates.
	 */
	import { config, folders, user } from '$lib/stores';
	import { chats } from '$lib/stores/chatList';
	import dayjs from '$lib/dayjs';
	import Icon from './Icon.svelte';

	export let onSelect: (e: { type: string; data: string }) => void = () => {};

	$: canUseFolders =
		($config?.features?.enable_folders ?? true) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.folders ?? true));

	$: canUseImages =
		($config?.features?.enable_image_generation ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.image_generation ?? false));

	type Workstream = {
		id: string;
		group: string;
		icon: string;
		title: string;
		description: string;
		prompt: string;
		attach?: boolean;
		image?: boolean;
	};

	const workstreams: Workstream[] = [
		{
			id: 'boq',
			group: 'Estimating & QS',
			icon: 'calculator',
			title: 'Review a bill of quantities',
			description: 'Check items, units, quantities and rates for gaps, duplicates and inconsistencies.',
			prompt:
				'Review the bill of quantities I am about to share. Check each section for missing items, duplicated lines, unit or quantity errors and rates that look inconsistent, and set out your findings as a table with a short recommendation for each.',
			attach: true
		},
		{
			id: 'estimate',
			group: 'Estimating & QS',
			icon: 'table',
			title: 'Sanity-check a cost estimate',
			description: 'Test assumptions, allowances and totals before an estimate goes out.',
			prompt:
				'I will share a cost estimate. Check the arithmetic, flag any assumptions or allowances that look out of line, and list the questions I should answer before this estimate is issued.',
			attach: true
		},
		{
			id: 'summarise',
			group: 'Documents',
			icon: 'document',
			title: 'Summarise a specification or report',
			description: 'Turn a long document into a brief with decisions, obligations and open questions.',
			prompt:
				'Summarise the document I am attaching into a one-page brief: purpose, key requirements, decisions taken, obligations on CTC ARCH, and open questions. Keep the language plain.',
			attach: true
		},
		{
			id: 'compare',
			group: 'Documents',
			icon: 'blueprint',
			title: 'Compare two specifications',
			description: 'Put two revisions side by side and surface what changed and what it affects.',
			prompt:
				'Compare the two specification documents I am attaching. Produce a table of differences, and highlight every change that could affect cost, programme or compliance.',
			attach: true
		},
		{
			id: 'data',
			group: 'Documents',
			icon: 'table',
			title: 'Analyse a spreadsheet',
			description: 'Read an Excel or CSV export and explain totals, trends and anomalies.',
			prompt:
				'Analyse the spreadsheet I am attaching. Explain what the data shows, calculate the key totals, point out anomalies or outliers, and suggest what I should check next.',
			attach: true
		},
		{
			id: 'email',
			group: 'Communication',
			icon: 'mail',
			title: 'Draft a client email',
			description: 'A clear, professional message on behalf of the project team.',
			prompt:
				'Draft a professional client email for me. First ask who it is for, what it needs to achieve and the key points, then write it in a clear, courteous CTC ARCH tone.'
		},
		{
			id: 'minutes',
			group: 'Communication',
			icon: 'schedule',
			title: 'Turn notes into meeting minutes',
			description: 'Structure rough notes into actions, owners and dates.',
			prompt:
				'Turn my meeting notes into formal minutes with attendees, decisions, actions (with owner and due date) and open items. I will paste the notes next.'
		},
		{
			id: 'planning',
			group: 'Design & Engineering',
			icon: 'compass',
			title: 'Construction planning assistance',
			description: 'Sequence activities, identify dependencies and flag programme risks.',
			prompt:
				'Help me plan the construction sequence for a package of work. Ask me for the scope and constraints, then propose a logical sequence of activities with dependencies and the main programme risks.'
		},
		{
			id: 'design',
			group: 'Design & Engineering',
			icon: 'route',
			title: 'Architecture and design questions',
			description: 'Design options, code considerations and technical explanations for the team.',
			prompt:
				'I have an architecture or engineering design question. Ask me for the context you need, then give me clear options with their trade-offs and the technical considerations I should check.'
		}
	];

	$: visibleWorkstreams = [
		...workstreams,
		...(canUseImages
			? [
					{
						id: 'image',
						group: 'Visualisation',
						icon: 'images',
						title: 'Generate an image',
						description: 'Describe a concept, material or scene and receive a generated image.',
						prompt: 'Generate an image of ',
						image: true
					} as Workstream
				]
			: [])
	];

	$: groups = visibleWorkstreams.reduce<Record<string, Workstream[]>>((acc, item) => {
		(acc[item.group] ??= []).push(item);
		return acc;
	}, {});

	$: recentChats = ($chats ?? []).slice(0, 6);
	$: recentFolders = ($folders ?? []).slice(0, 6);

	const when = (ts: number) => dayjs((ts ?? 0) * 1000).fromNow();
</script>

<div class="ctc-home-start">
	<section class="ctc-section" aria-labelledby="ctc-home-workstreams">
		<div class="ctc-section-head">
			<h2 class="ctc-section-title" id="ctc-home-workstreams">Start a piece of work</h2>
			<span class="ctc-muted" style="font-size: var(--ctc-fs-sm)">
				Inserts a starting brief into the composer — add files or details before sending.
			</span>
		</div>

		<div class="ctc-workstreams">
			{#each Object.entries(groups) as [group, items] (group)}
				<div class="ctc-workstream-group">
					<div class="ctc-workstream-group-label">{group}</div>
					{#each items as item (item.id)}
						<button
							type="button"
							class="ctc-workstream"
							on:click={() => onSelect({ type: 'prompt', data: item.prompt })}
						>
							<span class="ctc-workstream-icon"><Icon name={item.icon} size={16} /></span>
							<span class="min-w-0">
								<span class="ctc-workstream-title">{item.title}</span>
								<span class="ctc-workstream-desc">{item.description}</span>
							</span>
							{#if item.attach}
								<span class="ctc-workstream-hint" title="Attach the file after choosing this">
									<Icon name="attach" size={12} />
									File
								</span>
							{:else if item.image}
								<span class="ctc-workstream-hint">
									<Icon name="sparkle" size={12} />
									Image
								</span>
							{/if}
						</button>
					{/each}
				</div>
			{/each}
		</div>
	</section>

	{#if recentChats.length > 0 || (canUseFolders && recentFolders.length > 0)}
		<div class="ctc-home-columns">
			{#if recentChats.length > 0}
				<section class="ctc-section" aria-labelledby="ctc-home-recent">
					<div class="ctc-section-head">
						<h2 class="ctc-section-title" id="ctc-home-recent">Pick up where you left off</h2>
					</div>
					<div class="ctc-panel">
						{#each recentChats as chat (chat.id)}
							<a class="ctc-row ctc-row-compact" href="/c/{chat.id}">
								<span class="ctc-avatar ctc-avatar-sm ctc-avatar-soft">
									<Icon name="chats" size={12} />
								</span>
								<span class="min-w-0 flex-1">
									<span class="ctc-row-title ctc-truncate block">{chat.title}</span>
								</span>
								<span class="ctc-row-meta ctc-num" title={dayjs((chat.updated_at ?? 0) * 1000).format('LLL')}>
									{when(chat.updated_at)}
								</span>
							</a>
						{/each}
					</div>
				</section>
			{/if}

			{#if canUseFolders && recentFolders.length > 0}
				<section class="ctc-section" aria-labelledby="ctc-home-projects">
					<div class="ctc-section-head">
						<h2 class="ctc-section-title" id="ctc-home-projects">Your projects</h2>
						<a class="ctc-section-link" href="/projects">All projects</a>
					</div>
					<div class="ctc-panel">
						{#each recentFolders as folder (folder.id)}
							<a class="ctc-row ctc-row-compact" href="/folders/{folder.id}">
								<span class="ctc-avatar ctc-avatar-sm ctc-avatar-soft">
									<Icon name="projects" size={12} />
								</span>
								<span class="min-w-0 flex-1">
									<span class="ctc-row-title ctc-truncate block">{folder.name}</span>
								</span>
								{#if folder.shared || folder.user_id !== $user?.id || (folder.access_grants?.length ?? 0) > 0}
									<span class="ctc-badge">Shared</span>
								{/if}
								<span class="ctc-row-meta ctc-num" title={dayjs((folder.updated_at ?? 0) * 1000).format('LLL')}>
									{when(folder.updated_at)}
								</span>
							</a>
						{/each}
					</div>
				</section>
			{/if}
		</div>
	{/if}
</div>
