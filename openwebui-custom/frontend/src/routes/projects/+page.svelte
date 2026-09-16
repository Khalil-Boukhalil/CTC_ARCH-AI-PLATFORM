<script lang="ts">
	/**
	 * CTC ARCH Projects hub.
	 *
	 * A dedicated overview of the employee's projects (Open WebUI folders, which
	 * this product presents as projects). Uses only the existing folder APIs and
	 * stores: `getFolders`, `createNewFolder`, `getSharedFolders`, and the
	 * `folders` store the sidebar keeps in sync. Opening a project goes to the
	 * existing `/folders/{id}` route.
	 */
	import { onMount, getContext } from 'svelte';
	import { goto } from '$app/navigation';
	import { toast } from 'svelte-sonner';

	import { config, folders, user, WEBUI_NAME } from '$lib/stores';
	import { createNewFolder, getFolders, getSharedFolders } from '$lib/apis/folders';
	import dayjs from '$lib/dayjs';

	import PageHeader from '$lib/ctc/PageHeader.svelte';
	import Icon from '$lib/ctc/Icon.svelte';
	import Emoji from '$lib/components/common/Emoji.svelte';

	const i18n = getContext('i18n');

	let loading = true;
	let loadError = '';
	let sharedWithMe: any[] = [];
	let query = '';
	let view: 'grid' | 'list' = 'grid';
	let scope: 'all' | 'mine' | 'shared' = 'all';
	let sort: 'updated' | 'name' = 'updated';
	let showCreate = false;
	let newName = '';
	let creating = false;

	$: canCreate = $user?.role === 'admin' || ($user?.permissions?.features?.folders ?? true);

	type ProjectRow = {
		id: string;
		name: string;
		updated_at: number;
		created_at?: number;
		parent_id?: string | null;
		user_id?: string;
		shared?: boolean;
		access_grants?: unknown[];
		meta?: { icon?: string };
		isShared: boolean;
		isMine: boolean;
		parentName?: string;
	};

	const isSharedFolder = (folder: any) =>
		Boolean(
			folder?.shared ||
				(folder?.access_grants?.length ?? 0) > 0 ||
				(folder?.user_id && $user?.id && folder.user_id !== $user.id)
		);

	$: byId = new Map<string, any>(($folders ?? []).map((f: any) => [f.id, f]));

	$: rows = (() => {
		const own: ProjectRow[] = ($folders ?? []).map((f: any) => ({
			...f,
			isShared: isSharedFolder(f),
			isMine: !f.user_id || f.user_id === $user?.id,
			parentName: f.parent_id ? byId.get(f.parent_id)?.name : undefined
		}));
		const ownIds = new Set(own.map((f) => f.id));
		const shared: ProjectRow[] = (sharedWithMe ?? [])
			.filter((f: any) => !ownIds.has(f.id))
			.map((f: any) => ({ ...f, isShared: true, isMine: false }));
		return [...own, ...shared];
	})();

	$: filtered = rows
		.filter((row) => (scope === 'mine' ? row.isMine : scope === 'shared' ? row.isShared : true))
		.filter((row) => !query.trim() || row.name.toLowerCase().includes(query.trim().toLowerCase()))
		.sort((a, b) =>
			sort === 'name' ? a.name.localeCompare(b.name) : (b.updated_at ?? 0) - (a.updated_at ?? 0)
		);

	$: counts = {
		all: rows.length,
		mine: rows.filter((r) => r.isMine).length,
		shared: rows.filter((r) => r.isShared).length
	};

	const when = (ts?: number) => dayjs((ts ?? 0) * 1000).fromNow();
	const exact = (ts?: number) => dayjs((ts ?? 0) * 1000).format('LLL');

	const load = async () => {
		loading = true;
		loadError = '';
		try {
			const list = await getFolders(localStorage.token);
			folders.set((list ?? []).sort((a: any, b: any) => b.updated_at - a.updated_at));
			sharedWithMe = (await getSharedFolders(localStorage.token).catch(() => [])) ?? [];
		} catch (error) {
			loadError = `${error}`;
		} finally {
			loading = false;
		}
	};

	const create = async () => {
		const name = newName.trim();
		if (!name || creating) return;
		creating = true;
		try {
			const folder = await createNewFolder(localStorage.token, { name });
			newName = '';
			showCreate = false;
			await load();
			if (folder?.id) await goto(`/folders/${folder.id}`);
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			creating = false;
		}
	};

	onMount(() => {
		try {
			view = (localStorage.getItem('ctc-projects-view') as 'grid' | 'list') || 'grid';
		} catch {
			/* ignore */
		}
		load();
	});

	$: try {
		localStorage.setItem('ctc-projects-view', view);
	} catch {
		/* ignore */
	}
</script>

<svelte:head>
	<title>Projects · {$WEBUI_NAME}</title>
</svelte:head>

<div class="ctc-page">
	<PageHeader eyebrow="Workspace" title="Projects">
		<svelte:fragment slot="actions">
			{#if canCreate}
				<button class="ctc-btn ctc-btn-primary" on:click={() => (showCreate = true)}>
					<Icon name="plus" size={14} strokeWidth={2} />
					New project
				</button>
			{/if}
		</svelte:fragment>
	</PageHeader>

	<div class="ctc-page-scroll">
		<div class="ctc-page-inner">
			<div class="ctc-projects-toolbar">
				<div class="ctc-search">
					<Icon name="search" />
					<input
						class="ctc-field"
						type="search"
						placeholder="Search projects"
						bind:value={query}
						aria-label="Search projects"
					/>
				</div>

				<div class="ctc-segmented" role="tablist" aria-label="Project scope">
					<button role="tab" aria-selected={scope === 'all'} on:click={() => (scope = 'all')}>
						All <span class="ctc-tab-count">{counts.all}</span>
					</button>
					<button role="tab" aria-selected={scope === 'mine'} on:click={() => (scope = 'mine')}>
						Mine <span class="ctc-tab-count">{counts.mine}</span>
					</button>
					<button role="tab" aria-selected={scope === 'shared'} on:click={() => (scope = 'shared')}>
						Shared <span class="ctc-tab-count">{counts.shared}</span>
					</button>
				</div>

				<select class="ctc-field ctc-field-inline" bind:value={sort} aria-label="Sort projects">
					<option value="updated">Recently updated</option>
					<option value="name">Name A–Z</option>
				</select>

				<div class="ctc-segmented" role="group" aria-label="View" style="margin-left: auto">
					<button aria-selected={view === 'grid'} on:click={() => (view = 'grid')} aria-label="Grid view">
						<Icon name="grid" size={14} />
					</button>
					<button aria-selected={view === 'list'} on:click={() => (view = 'list')} aria-label="List view">
						<Icon name="list" size={14} />
					</button>
				</div>
			</div>

			{#if loading}
				<div class="ctc-projects-grid" aria-busy="true">
					{#each Array(6) as _}
						<div class="ctc-card ctc-project-card">
							<div class="ctc-project-card-top">
								<div class="ctc-skeleton" style="width: 34px; height: 34px"></div>
								<div style="flex: 1">
									<div class="ctc-skeleton" style="height: 14px; width: 60%"></div>
									<div class="ctc-skeleton" style="height: 10px; width: 35%; margin-top: 8px"></div>
								</div>
							</div>
							<div class="ctc-skeleton" style="height: 10px; width: 45%; margin-top: auto"></div>
						</div>
					{/each}
				</div>
			{:else if loadError}
				<div class="ctc-panel">
					<div class="ctc-empty">
						<div class="ctc-empty-icon"><Icon name="warning" size={18} /></div>
						<div class="ctc-empty-title">Projects could not be loaded</div>
						<p class="ctc-empty-text">{loadError}</p>
						<div class="ctc-empty-actions">
							<button class="ctc-btn ctc-btn-secondary" on:click={load}>
								<Icon name="refresh" size={14} />
								Try again
							</button>
						</div>
					</div>
				</div>
			{:else if filtered.length === 0}
				<div class="ctc-panel">
					<div class="ctc-empty">
						<div class="ctc-empty-icon"><Icon name="projects" size={18} /></div>
						{#if rows.length === 0}
							<div class="ctc-empty-title">No projects yet</div>
							<p class="ctc-empty-text">
								A project keeps the conversations about one job together. Create one for a
								tender, a site or a client and move conversations into it from the sidebar.
							</p>
							{#if canCreate}
								<div class="ctc-empty-actions">
									<button class="ctc-btn ctc-btn-primary" on:click={() => (showCreate = true)}>
										<Icon name="plus" size={14} strokeWidth={2} />
										Create your first project
									</button>
								</div>
							{/if}
						{:else}
							<div class="ctc-empty-title">No projects match</div>
							<p class="ctc-empty-text">Try a different search or switch the scope to “All”.</p>
							<div class="ctc-empty-actions">
								<button
									class="ctc-btn ctc-btn-secondary"
									on:click={() => {
										query = '';
										scope = 'all';
									}}
								>
									Clear filters
								</button>
							</div>
						{/if}
					</div>
				</div>
			{:else if view === 'grid'}
				<div class="ctc-projects-grid">
					{#each filtered as project (project.id)}
						<a class="ctc-card ctc-card-hover ctc-project-card" href="/folders/{project.id}">
							<div class="ctc-project-card-top">
								<span class="ctc-project-card-icon">
									{#if project.meta?.icon}
										<Emoji shortCode={project.meta.icon} />
									{:else}
										<Icon name="projects" size={16} />
									{/if}
								</span>
								<span class="min-w-0">
									<span class="ctc-project-card-name block">{project.name}</span>
									{#if project.parentName}
										<span class="ctc-project-card-path block ctc-truncate">
											in {project.parentName}
										</span>
									{/if}
								</span>
							</div>
							<div class="ctc-project-card-foot">
								<span class="ctc-project-card-badges">
									{#if project.isShared}
										<span class="ctc-badge ctc-badge-accent">
											<Icon name="shared" size={11} />
											Shared
										</span>
									{/if}
									{#if !project.isMine}
										<span class="ctc-badge">Shared with me</span>
									{/if}
								</span>
								<span class="ctc-num" title={exact(project.updated_at)}>
									Updated {when(project.updated_at)}
								</span>
							</div>
						</a>
					{/each}
				</div>
			{:else}
				<div class="ctc-panel">
					<div class="ctc-table-wrap">
						<table class="ctc-table ctc-projects-table">
							<thead>
								<tr>
									<th scope="col">Project</th>
									<th scope="col">Access</th>
									<th scope="col">Location</th>
									<th scope="col" class="ctc-th-num">Updated</th>
									<th scope="col"><span class="sr-only">Open</span></th>
								</tr>
							</thead>
							<tbody>
								{#each filtered as project (project.id)}
									<tr>
										<td>
											<a class="flex items-center gap-2" href="/folders/{project.id}" style="color: inherit; text-decoration: none;">
												<span class="ctc-avatar ctc-avatar-sm ctc-avatar-soft">
													{#if project.meta?.icon}
														<Emoji shortCode={project.meta.icon} />
													{:else}
														<Icon name="projects" size={12} />
													{/if}
												</span>
												<span class="ctc-truncate" style="max-width: 32rem">{project.name}</span>
											</a>
										</td>
										<td>
											{#if !project.isMine}
												<span class="ctc-badge">Shared with me</span>
											{:else if project.isShared}
												<span class="ctc-badge ctc-badge-accent">Shared</span>
											{:else}
												<span class="ctc-badge">Private</span>
											{/if}
										</td>
										<td class="ctc-td-muted">{project.parentName ?? '—'}</td>
										<td class="ctc-td-num ctc-td-muted" title={exact(project.updated_at)}>
											{when(project.updated_at)}
										</td>
										<td class="ctc-td-num">
											<a class="ctc-btn ctc-btn-ghost ctc-btn-sm" href="/folders/{project.id}">
												Open
												<Icon name="arrowRight" size={13} />
											</a>
										</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				</div>
			{/if}
		</div>
	</div>
</div>

{#if showCreate}
	<div class="ctc-scrim" role="presentation" on:click|self={() => (showCreate = false)}>
		<form class="ctc-dialog" role="dialog" aria-modal="true" aria-labelledby="ctc-new-project-title" on:submit|preventDefault={create}>
			<div class="ctc-dialog-head">
				<h2 class="ctc-dialog-title" id="ctc-new-project-title">New project</h2>
				<p class="ctc-dialog-text">
					Projects keep conversations about one job together. You can rename, share or
					delete it later from the project page.
				</p>
			</div>
			<div class="ctc-dialog-body">
				<label class="ctc-label" for="ctc-new-project-name">Project name</label>
				<!-- svelte-ignore a11y-autofocus -->
				<input
					id="ctc-new-project-name"
					class="ctc-field"
					bind:value={newName}
					placeholder="e.g. Marina Tower — Fit-out"
					autofocus
					required
				/>
			</div>
			<div class="ctc-dialog-foot">
				<button type="button" class="ctc-btn ctc-btn-secondary" on:click={() => (showCreate = false)}>
					{$i18n.t('Cancel')}
				</button>
				<button type="submit" class="ctc-btn ctc-btn-primary" disabled={!newName.trim() || creating}>
					{creating ? 'Creating…' : 'Create project'}
				</button>
			</div>
		</form>
	</div>
{/if}
